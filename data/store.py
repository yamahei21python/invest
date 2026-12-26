"""data/store.py — 中央Parquetストア"""
from __future__ import annotations

import datetime
from pathlib import Path

import polars as pl

_SOURCE_MAP: dict[str, str] = {
    "yahoo": "yahoo_ohlcv.parquet",
    "yahoo_index": "yahoo_index.parquet",
    "vi": "vi_daily.parquet",
    "vi_monthly": "vi_monthly.parquet",
    "fundamentals": "kabutan_fundamentals.parquet",
}


class DataStore:
    """中央Parquetストア — 全銘柄データを1ファイルに統合管理。

    ファイル構成:
        store_dir/
        ├── yahoo_ohlcv.parquet
        ├── yahoo_index.parquet
        ├── vi_daily.parquet
        ├── vi_monthly.parquet
        └── kabutan_fundamentals.parquet

    設計方針:
        - 全銘柄を1ファイルに格納（銘柄別ファイルは廃止）
        - BT実行時は1回の読込で全銘柄取得 → 高速
        - 不足データのみ API 呼出 → Parquet に追記 → 再現性担保
        - 重複排除: Date + symbol の複合キーで upsert
    """

    def __init__(self, store_dir: str = "data/store") -> None:
        """ストアディレクトリを初期化。

        Args:
            store_dir: Parquetファイル保存ディレクトリパス。
        """
        self._store_dir = Path(store_dir)
        self._store_dir.mkdir(parents=True, exist_ok=True)
        # 同一Parquetの繰り返し読込を避ける（mtimeで陳腐化判定）
        self._read_cache: dict[str, tuple[int, pl.DataFrame]] = {}

    def _parquet_path(self, source: str) -> Path:
        """source → ファイルパス解決。

        Args:
            source: データソース名 ("yahoo", "yahoo_index", "vi", "vi_monthly", "fundamentals")

        Returns:
            ParquetファイルのPath
        """
        filename = _SOURCE_MAP.get(source, f"{source}.parquet")
        return self._store_dir / filename

    def save(self, source: str, df: pl.DataFrame) -> None:
        """DataFrameをParquetに保存（upsert）。

        1. 既存Parquetを読込（存在すれば）
        2. 新規dfと結合 → dedup（Date+symbol または Date 単独）→ sort
        3. Parquetに書戻し

        Args:
            source: データソース名
            df: 保存するDataFrame（Date 列必須）
        """
        path = self._parquet_path(source)
        if path.exists():
            existing = pl.read_parquet(path)
            # 既存parquetのInt64列と新規Float64列の混在を許容（Float64へ昇格）
            df = pl.concat([existing, df], how="vertical_relaxed")
        # VI等は symbol 列なし。Date+symbol または Date 単独で dedup
        if "symbol" in df.columns:
            df = df.unique(subset=["Date", "symbol"], keep="last")
        else:
            df = df.unique(subset=["Date"], keep="last")
        df = df.sort("Date")
        df.write_parquet(path)
        self._read_cache[source] = (path.stat().st_mtime_ns, df)

    def _read(self, source: str) -> pl.DataFrame:
        """Parquet読込。ファイル不存在時は空DataFrameを返す。

        mtime一致時はメモリキャッシュを返す（大量銘柄ループのI/O削減）。
        """
        path = self._parquet_path(source)
        if not path.exists():
            self._read_cache.pop(source, None)
            return pl.DataFrame()
        mtime = path.stat().st_mtime_ns
        cached = self._read_cache.get(source)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        df = pl.read_parquet(path)
        self._read_cache[source] = (mtime, df)
        return df

    def get_ohlcv(
        self, source: str, symbol: str, start: str, end: str,
    ) -> pl.DataFrame | None:
        """指定銘柄・期間のデータを取得。

        Args:
            source: "yahoo" | "yahoo_index"
            symbol: 銘柄コード
            start, end: 日付範囲（YYYY-MM-DD）

        Returns:
            指定期間が完全にカバーされていれば DataFrame、不足時は None
        """
        if not self.has_data(source, symbol, start, end):
            return None
        df = self._read(source)
        start_dt = datetime.date.fromisoformat(start)
        end_dt = datetime.date.fromisoformat(end)
        return (
            df.filter(pl.col("symbol") == symbol)
            .filter((pl.col("Date") >= start_dt) & (pl.col("Date") <= end_dt))
            .sort("Date")
        )

    def get_ohlcv_batch(
        self, source: str, symbols: list[str], start: str, end: str,
    ) -> pl.DataFrame:
        """複数銘柄一括取得。

        Args:
            source: データソース名
            symbols: 銘柄コードリスト
            start, end: 日付範囲

        Returns:
            フィルタ済みDataFrame
        """
        df = self._read(source)
        if df.is_empty():
            return pl.DataFrame()
        start_dt = datetime.date.fromisoformat(start)
        end_dt = datetime.date.fromisoformat(end)
        return (
            df.filter(pl.col("symbol").is_in(symbols))
            .filter((pl.col("Date") >= start_dt) & (pl.col("Date") <= end_dt))
            .sort("Date")
        )

    def has_data(
        self, source: str, symbol: str, start: str, end: str,
    ) -> bool:
        """指定期間のデータが揃っているか判定。

        Args:
            source: データソース名
            symbol: 銘柄コード
            start, end: 日付範囲

        Returns:
            データが存在すれば True
        """
        df = self._read(source)
        if df.is_empty():
            return False
        start_dt = datetime.date.fromisoformat(start)
        end_dt = datetime.date.fromisoformat(end)
        filtered = df.filter(
            (pl.col("symbol") == symbol)
            & (pl.col("Date") >= start_dt)
            & (pl.col("Date") <= end_dt)
        )
        return filtered.shape[0] > 0

    def missing_symbols(
        self, source: str, symbols: list[str], start: str, end: str,
    ) -> list[str]:
        """不足銘柄リストを返す。

        Args:
            source: データソース名
            symbols: 確認対象の銘柄コードリスト
            start, end: 日付範囲

        Returns:
            データが不足している銘柄コードのリスト
        """
        return [s for s in symbols if not self.has_data(source, s, start, end)]

    def save_fundamentals(self, df: pl.DataFrame) -> None:
        """fundamentals DataFrame を一括保存（upsert）。

        Args:
            df: symbol 列を含む DataFrame
        """
        path = self._parquet_path("fundamentals")
        if path.exists():
            existing = pl.read_parquet(path)
            # 型不一致解消: null列をupcast
            cast_map: dict[str, type[pl.DataType]] = {
                "market_cap": pl.Float64,
                "next_earnings_date": pl.Date,
                "fetched_at": pl.Date,
            }
            for col, dtype in cast_map.items():
                if col in existing.columns and col in df.columns:
                    if existing[col].dtype != dtype:
                        existing = existing.with_columns(pl.col(col).cast(dtype))
                    if df[col].dtype != dtype:
                        df = df.with_columns(pl.col(col).cast(dtype))
            df = pl.concat([existing, df], how="vertical")
        df = df.unique(subset=["symbol"], keep="last")
        df.write_parquet(path)

    def get_fundamentals(self, symbol: str) -> dict[str, object] | None:
        """kabutan_fundamentals.parquet からセクター等を取得。

        Args:
            symbol: 銘柄コード

        Returns:
            該当銘柄のデータ辞書、存在しなければ None
        """
        df = self._read("fundamentals")
        if df.is_empty():
            return None
        filtered = df.filter(pl.col("symbol") == symbol)
        if filtered.is_empty():
            return None
        row = filtered.row(0, named=True)
        return dict(row)

    def get_fundamentals_batch(self, symbols: list[str]) -> pl.DataFrame:
        """複数銘柄のfundamentalsを一括取得（left_join用）。

        Args:
            symbols: 銘柄コードリスト（例: ["7203", "9984"]）

        Returns:
            symbol, sector, market_cap, next_earnings_date の DataFrame
            該当なしの場合は空 DataFrame（join時に fill_null で通過）
        """
        df = self._read("fundamentals")
        if df.is_empty():
            return pl.DataFrame()
        return df.filter(pl.col("symbol").is_in(symbols))

    def has_fundamentals(self) -> bool:
        """fundamentals.parquet が存在し、空でないか判定。

        Returns:
            データ存在時 True
        """
        df = self._read("fundamentals")
        return not df.is_empty()
