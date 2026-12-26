"""data/yahoo.py — yfinance 連携（過去データ・指数データ）"""
from __future__ import annotations

import datetime
import logging
import warnings
from typing import Any, cast

import pandas as pd
import polars as pl
import yfinance as yf

from data.store import DataStore

logger = logging.getLogger(__name__)

# yfinanceの "possibly delisted" 等の警告を抑制
warnings.filterwarnings("ignore", message=".*possibly delisted.*")
warnings.filterwarnings("ignore", message=".*No timezone found.*")


class YahooFetcher:
    """yfinance 連携。

    バックテスト用過去データ・指数データの取得を担当。
    """

    # 営業日バッファ: min_dateがstart+BUFFER以内ならbackfill不要とみなす
    BACKFILL_BUFFER_DAYS = 7
    # 最新データ差分取得時の重複取得余裕（取りこぼし・修正値を拾う）
    TAIL_PAD_DAYS = 5
    # yfinance 一括ダウンロードのチャンクサイズ
    BATCH_CHUNK_SIZE = 100

    def __init__(self, store: DataStore, config: dict[str, Any]) -> None:
        """初期化。

        Args:
            store: DataStore インスタンス
            config: 設定辞書
        """
        self.store = store
        self.config = config

    @staticmethod
    def _hist_to_pl(hist: pd.DataFrame, symbol: str) -> pl.DataFrame:
        """yfinance hist DataFrame を Polars OHLCV DataFrame に変換。

        Args:
            hist: yfinance Ticker.history() の戻り値。
            symbol: 銘柄コード。

        Returns:
            Date, symbol, Open, High, Low, Close, Volume 列の DataFrame。
        """
        pdf = hist.reset_index()
        df = pl.from_pandas(pdf)
        df = df.with_columns([
            pl.col("Date").cast(pl.Date),
            pl.lit(symbol).alias("symbol"),
        ])
        # yfinanceは銘柄・日によってVolume等がInt64になるためFloat64に揃える
        for col in ("Open", "High", "Low", "Close", "Volume"):
            df = df.with_columns(pl.col(col).cast(pl.Float64))
        return df.select(["Date", "symbol", "Open", "High", "Low", "Close", "Volume"])

    def _needs_backfill(self, symbol: str, start_dt: datetime.date) -> bool:
        """指定期間のbackfill要否判定。

        Args:
            symbol: 銘柄コード
            start_dt: 要求開始日

        Returns:
            backfill必要なら True
        """
        all_cached = self.store._read("yahoo")
        if all_cached.is_empty() or "symbol" not in all_cached.columns:
            return True
        sym_data = all_cached.filter(pl.col("symbol") == symbol)
        if sym_data.is_empty():
            return True
        min_date: datetime.date = sym_data["Date"].min()
        buffer = datetime.timedelta(days=self.BACKFILL_BUFFER_DAYS)
        return min_date > start_dt + buffer

    def _fetch_and_save(
        self, symbol: str, start: str, end: str, source: str = "yahoo",
    ) -> bool:
        """yfinanceから期間取得してstoreに保存。

        Args:
            symbol: 銘柄コード。
            start: 開始日（YYYY-MM-DD）。
            end: 終了日（YYYY-MM-DD、yfinance仕様で排他）。
            source: 保存先ソース（"yahoo" | "yahoo_index"）。

        Returns:
            データを取得・保存できたなら True。
        """
        ticker = yf.Ticker(symbol)
        hist = ticker.history(start=start, end=end, auto_adjust=True)
        if hist is None or hist.empty:
            logger.warning("yfinance returned empty data for %s", symbol)
            return False
        self.store.save(source, self._hist_to_pl(hist, symbol))
        return True

    def get_ohlcv(self, symbol: str, start: str, end: str) -> pl.DataFrame:
        """yfinance経由でOHLCV取得 → Polars変換。

        キャッシュの不足分だけをAPI取得する（先頭backfill + 末尾差分更新）。

        1. store確認（無ければ start〜end を全件取得）
        2. min_date が start+BUFFER より後 → start〜min_date前日 をbackfill
        3. max_date が end より前 → max_date付近〜end の差分を取得
        4. storeから指定期間を返却

        Args:
            symbol: 銘柄コード
            start: 開始日（YYYY-MM-DD）
            end: 終了日（YYYY-MM-DD）

        Returns:
            Date, symbol, Open, High, Low, Close, Volume 列の DataFrame
        """
        start_dt = datetime.date.fromisoformat(start)
        end_dt = datetime.date.fromisoformat(end)

        all_cached = self.store._read("yahoo")
        sym_data = (
            all_cached.filter(pl.col("symbol") == symbol)
            if not all_cached.is_empty() and "symbol" in all_cached.columns
            else pl.DataFrame()
        )

        if sym_data.is_empty():
            self._fetch_and_save(symbol, start, end)
        else:
            buffer = datetime.timedelta(days=self.BACKFILL_BUFFER_DAYS)
            min_date = cast(datetime.date, sym_data["Date"].min())
            max_date = cast(datetime.date, sym_data["Date"].max())
            if min_date > start_dt + buffer:
                fetch_end = (min_date - datetime.timedelta(days=1)).isoformat()
                if fetch_end > start:
                    self._fetch_and_save(symbol, start, fetch_end)
            if max_date < end_dt:
                fetch_start = (
                    max_date - datetime.timedelta(days=self.TAIL_PAD_DAYS)
                ).isoformat()
                self._fetch_and_save(symbol, fetch_start, end)

        result = self.store.get_ohlcv("yahoo", symbol, start, end)
        return result if result is not None else pl.DataFrame()

    @staticmethod
    def _download_batch(
        symbols: list[str], start: str, end: str,
    ) -> tuple[dict[str, pl.DataFrame], bool]:
        """yfinance downloadで複数銘柄を一括取得。

        Args:
            symbols: 銘柄コードリスト。
            start: 開始日（YYYY-MM-DD）。
            end: 終了日（YYYY-MM-DD、排他）。

        Returns:
            (symbol → OHLCV DataFrame のdict, API呼び出しが成功したか)。
            失敗時は空dict・Falseを返す（呼び出し側でper-symbolフォールバック）。
        """
        try:
            pdf = yf.download(
                tickers=symbols,
                start=start,
                end=end,
                auto_adjust=True,
                group_by="ticker",
                threads=True,
                progress=False,
            )
        except Exception as e:
            logger.warning("yfinance batch download failed: %s", e)
            return {}, False

        if pdf is None or pdf.empty:
            return {}, True

        required = ["Open", "High", "Low", "Close", "Volume"]
        out: dict[str, pl.DataFrame] = {}
        multi = isinstance(pdf.columns, pd.MultiIndex)
        for sym in symbols:
            try:
                if multi:
                    if sym not in pdf.columns.get_level_values(0):
                        continue
                    sub = pdf[sym].dropna(how="all")
                else:
                    if len(symbols) != 1:
                        continue
                    sub = pdf.dropna(how="all")
                if sub.empty or not all(c in sub.columns for c in required):
                    continue
                out[sym] = YahooFetcher._hist_to_pl(sub[required], sym)
            except Exception:
                continue
        return out, True

    def update_universe_ohlcv(
        self, symbols: list[str], start: str, end: str,
    ) -> tuple[int, int, list[str]]:
        """ユニバース全銘柄のOHLCVを差分更新（一括ダウンロード）。

        キャッシュが揃っている銘柄は末尾の不足日のみ、新規銘柄は start〜end を
        yfinance download でまとめて取得し、1回だけ store に保存する。

        Args:
            symbols: 対象銘柄コードリスト。
            start: 取得開始日（YYYY-MM-DD）。
            end: 取得終了日（YYYY-MM-DD）。

        Returns:
            (api_count, up_to_date_count, failed_symbols)。
            api_count: APIからデータを取得した銘柄数。
            up_to_date_count: キャッシュ済みでAPI不要だった銘柄数。
            failed_symbols: 取得失敗またはデータなしだった銘柄リスト。
        """
        start_dt = datetime.date.fromisoformat(start)
        end_dt = datetime.date.fromisoformat(end)
        buffer = datetime.timedelta(days=self.BACKFILL_BUFFER_DAYS)

        all_cached = self.store._read("yahoo")
        min_map: dict[str, datetime.date] = {}
        max_map: dict[str, datetime.date] = {}
        if not all_cached.is_empty() and "symbol" in all_cached.columns:
            stats = all_cached.group_by("symbol").agg(
                pl.col("Date").min().alias("min_date"),
                pl.col("Date").max().alias("max_date"),
            )
            for row in stats.iter_rows(named=True):
                min_map[str(row["symbol"])] = cast(datetime.date, row["min_date"])
                max_map[str(row["symbol"])] = cast(datetime.date, row["max_date"])

        full_symbols: list[str] = []
        tail_symbols: list[str] = []
        up_to_date = 0
        tail_start: datetime.date | None = None
        for sym in symbols:
            mn = min_map.get(sym)
            mx = max_map.get(sym)
            if mn is None or mx is None or mn > start_dt + buffer:
                full_symbols.append(sym)
            elif mx < end_dt:
                tail_symbols.append(sym)
                cand = mx - datetime.timedelta(days=self.TAIL_PAD_DAYS)
                if tail_start is None or cand < tail_start:
                    tail_start = cand
            else:
                up_to_date += 1

        frames: list[pl.DataFrame] = []
        api_count = 0
        failed: list[str] = []

        groups: list[tuple[str, list[str]]] = []
        if full_symbols:
            groups.append((start, full_symbols))
        if tail_symbols and tail_start is not None:
            groups.append((tail_start.isoformat(), tail_symbols))

        for group_start, group_symbols in groups:
            for i in range(0, len(group_symbols), self.BATCH_CHUNK_SIZE):
                chunk = group_symbols[i:i + self.BATCH_CHUNK_SIZE]
                data, ok = self._download_batch(chunk, group_start, end)
                if not ok:
                    # バッチ失敗時のみ銘柄ごとにフォールバック
                    for sym in chunk:
                        try:
                            ticker = yf.Ticker(sym)
                            hist = ticker.history(start=group_start, end=end, auto_adjust=True)
                            if hist is not None and not hist.empty:
                                data[sym] = self._hist_to_pl(hist, sym)
                        except Exception as e:
                            logger.info("✗ %s: %s", sym, e)
                for sym in chunk:
                    df = data.get(sym)
                    if df is not None and not df.is_empty():
                        frames.append(df)
                        api_count += 1
                    else:
                        failed.append(sym)

        if frames:
            self.store.save("yahoo", pl.concat(frames, how="vertical"))

        return api_count, up_to_date, failed

    def get_ohlcv_batch(self, symbols: list[str], start: str, end: str) -> pl.DataFrame:
        """複数銘柄一括取得。

        1. store確認 → 不足のみ yfinance API → store.save() → 再取得
        2. start以前のデータがない銘柄もbackfill

        Args:
            symbols: 銘柄コードリスト
            start: 開始日
            end: 終了日

        Returns:
            全銘柄のOHLCV DataFrame
        """
        start_dt = datetime.date.fromisoformat(start)
        all_cached = self.store._read("yahoo")
        if all_cached.is_empty() or "symbol" not in all_cached.columns:
            for symbol in symbols:
                self.get_ohlcv(symbol, start, end)
        else:
            for symbol in symbols:
                sym_data = all_cached.filter(pl.col("symbol") == symbol)
                needs_fetch = (
                    sym_data.is_empty()
                    or sym_data["Date"].min() > start_dt
                )
                if needs_fetch:
                    self.get_ohlcv(symbol, start, end)

        return self.store.get_ohlcv_batch("yahoo", symbols, start, end)

    def get_stock_list(self) -> pl.DataFrame:
        """東証上場銘柄一覧（スタブ）。

        yfinanceの銘柄リストは不完全のため、実運用は kabutan / universe.csv を使用。

        Returns:
            空の DataFrame
        """
        logger.warning("YahooFetcher.get_stock_list is a stub. Use kabutan or universe.csv.")
        return pl.DataFrame()

    def get_index(self, symbol: str = "^N225", period: str = "2y") -> pl.DataFrame:
        """指数データ取得（市場環境フィルタ用）。

        Args:
            symbol: 指数コード（デフォルト: ^N225）
            period: yfinance period（デフォルト: "2y"）

        Returns:
            OHLCV DataFrame
        """
        ticker = yf.Ticker(symbol)
        hist = ticker.history(period=period, auto_adjust=True)

        if hist.empty:
            return pl.DataFrame()

        df = self._hist_to_pl(hist, symbol)

        self.store.save("yahoo_index", df)
        return df

    def get_index_by_range(
        self, symbol: str = "^N225", start: str = "2024-01-01", end: str = "",
    ) -> pl.DataFrame:
        """指数データを期間指定で取得（キャッシュ対応）。

        1. store 確認 → 不足時のみ yfinance API → store.save()

        Args:
            symbol: 指数コード（デフォルト: ^N225）
            start: 開始日（YYYY-MM-DD）
            end: 終了日（YYYY-MM-DD、省略=今日）

        Returns:
            指定期間のOHLCV DataFrame
        """
        end_date = end or datetime.date.today().isoformat()
        end_dt = datetime.date.fromisoformat(end_date)

        cached = self.store.get_ohlcv("yahoo_index", symbol, start, end_date)
        if cached is not None:
            # 末尾が古ければ差分取得
            max_date = cast(datetime.date, cached["Date"].max())
            if max_date < end_dt:
                fetch_start = (
                    max_date - datetime.timedelta(days=self.TAIL_PAD_DAYS)
                ).isoformat()
                self._fetch_and_save(symbol, fetch_start, end_date, source="yahoo_index")
                cached = self.store.get_ohlcv("yahoo_index", symbol, start, end_date)
            return cached if cached is not None else pl.DataFrame()

        self._fetch_and_save(symbol, start, end_date, source="yahoo_index")
        cached = self.store.get_ohlcv("yahoo_index", symbol, start, end_date)
        return cached if cached is not None else pl.DataFrame()

    def get_fundamentals_from_info(self, symbol: str) -> dict[str, Any]:
        """yfinance Ticker.info から fundamentals 取得（米国株用）。

        Args:
            symbol: 銘柄コード（例: "AAPL"）

        Returns:
            {"sector": str, "market_cap": float, "next_earnings_date": date|None, "fetched_at": date}
        """
        ticker = yf.Ticker(symbol)
        info = ticker.info

        sector = info.get("sector") or info.get("industry") or "Unknown"
        market_cap = info.get("marketCap")

        # earnings_dates から直近の未来日を取得
        next_earnings_date = None
        try:
            ed = ticker.earnings_dates
            if ed is not None and not ed.empty:
                future = ed[ed.index > pd.Timestamp.now()]
                if not future.empty:
                    next_earnings_date = future.index[0].date()
        except Exception:
            pass

        return {
            "sector": sector,
            "market_cap": float(market_cap) if market_cap else None,
            "next_earnings_date": next_earnings_date,
            "fetched_at": datetime.date.today(),
        }

    def get_fundamentals_batch_from_info(self, symbols: list[str]) -> pl.DataFrame:
        """複数銘柄の fundamentals を yfinance Ticker.info から一括取得。

        Args:
            symbols: 銘柄コードリスト

        Returns:
            symbol, sector, market_cap, next_earnings_date, fetched_at の DataFrame
        """
        records = []
        for symbol in symbols:
            try:
                info = self.get_fundamentals_from_info(symbol)
                records.append({"symbol": symbol, **info})
            except Exception as e:
                logger.warning("fundamentals failed for %s: %s", symbol, e)
                records.append({
                    "symbol": symbol,
                    "sector": "Unknown",
                    "market_cap": None,
                    "next_earnings_date": None,
                    "fetched_at": datetime.date.today(),
                })
        if not records:
            return pl.DataFrame()
        return pl.DataFrame(records)
