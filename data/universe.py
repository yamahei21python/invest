"""universe.csv 管理 — 純粋ロジック（printなし）。"""
from __future__ import annotations

import datetime
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

if TYPE_CHECKING:
    from data.store import DataStore


@dataclass
class UpdateResult:
    """universe更新結果。

    Attributes:
        updated: 既存コードの added_at 更新数
        added: 新規追加数
        removed: 上限超過による削除数
    """

    updated: int = 0
    added: int = 0
    removed: int = 0

    def __bool__(self) -> bool:
        """何らかの変更があった場合 True。"""
        return self.updated > 0 or self.added > 0 or self.removed > 0


class UniverseManager:
    """universe.csv の読込・更新・保存を管理。

    Args:
        store: DataStore インスタンス（fundamentals保存用）
        config: settings.yaml の global_config dict
        universe_path: universe.csv のパス（省略時はconfigから解決）
    """

    def __init__(
        self,
        store: DataStore,
        config: dict[str, Any],
        universe_path: str | None = None,
    ) -> None:
        self._store = store
        self._config = config
        self._universe_path = universe_path or self._resolve_path()
        self._data_cfg = config.get("data", {})

    def _resolve_path(self) -> str:
        """configからuniverse.csvパスを解決。"""
        return (
            self._config.get("global", {}).get("universe_path")
            or self._config.get("backtest", {}).get("universe")
            or "config/universe.csv"
        )

    # ------------------------------------------------------------------
    # load / save
    # ------------------------------------------------------------------

    def load(self) -> pl.DataFrame:
        """universe.csv を読込。ファイル不在時は空DataFrame。

        Returns:
            schema: code(String), name, sector, source, added_at
        """
        path = Path(self._universe_path)
        if not path.exists():
            return pl.DataFrame({
                "code": pl.Series([], dtype=pl.String),
                "name": pl.Series([], dtype=pl.String),
                "sector": pl.Series([], dtype=pl.String),
                "source": pl.Series([], dtype=pl.String),
                "added_at": pl.Series([], dtype=pl.String),
            })

        universe = pl.read_csv(
            self._universe_path,
            schema_overrides={"code": pl.String, "added_at": pl.String},
        )
        if "source" not in universe.columns:
            universe = universe.with_columns(pl.lit("high").alias("source"))
        return universe

    def save(self, universe: pl.DataFrame) -> None:
        """universe DataFrame を CSV に書出し。

        Args:
            universe: 保存対象のDataFrame
        """
        universe.write_csv(self._universe_path)

    # ------------------------------------------------------------------
    # update_from_kabutan
    # ------------------------------------------------------------------

    def update_from_kabutan(self, mode: str = "high") -> UpdateResult:
        """kabutanリストから universe を更新。

        Args:
            mode: "high" / "low" / "all"

        Returns:
            UpdateResult
        """
        from data.kabutan import KabutanScraper

        ks = KabutanScraper(self._store, self._data_cfg)

        def _kabutan_fund(code: str, row: Any, today: datetime.date) -> pl.DataFrame | None:
            fund = ks.get_fundamentals(code)
            sector = fund.get("sector") or "不明"
            return pl.DataFrame([{
                "symbol": code,
                "sector": sector,
                "market_cap": fund.get("market_cap"),
                "next_earnings_date": fund.get("next_earnings_date"),
                "fetched_at": today,
            }])

        return self._update_from_scraper(ks, mode, fundamentals_fn=_kabutan_fund)

    def _update_from_finviz(self, mode: str = "high") -> UpdateResult:
        """Finvizリストから universe を更新（米国株用）。"""
        from data.finviz import FinvizScraper

        fs = FinvizScraper(self._store, self._data_cfg)

        def _finviz_fund(code: str, row: Any, today: datetime.date) -> pl.DataFrame | None:
            sector = str(row.get("sector", "Unknown")) or "Unknown"
            market_cap = self._parse_market_cap(str(row.get("market_cap", "")))
            return pl.DataFrame([{
                "symbol": code,
                "sector": sector,
                "market_cap": market_cap,
                "next_earnings_date": None,
                "fetched_at": today,
            }])

        return self._update_from_scraper(fs, mode, fundamentals_fn=_finviz_fund)

    def _update_from_scraper(
        self,
        scraper: Any,
        mode: str,
        fundamentals_fn: Any = None,
    ) -> UpdateResult:
        """scraperから銘柄リストを取得し、universeを更新する共通フロー。

        処理フロー:
            1. scraper.get_stocks() で銘柄リスト取得
            2. 既存universeの added_at/source 更新
            3. 未登録コードを新規追加 + fundamentals保存
            4. max_universe_size 超過分を added_at 昇順で削除
            5. CSV書出し

        Args:
            scraper: get_stocks(mode) を持つスクレイパー
            mode: "high" / "low" / "all"
            fundamentals_fn: (code, row, today) -> fund_df のコールバック

        Returns:
            UpdateResult
        """
        stocks = scraper.get_stocks(mode)
        if stocks.is_empty():
            return UpdateResult()

        today_str = datetime.date.today().isoformat()
        today = datetime.date.today()

        universe = self.load()
        existing_codes = (
            set(universe["code"].to_list()) if not universe.is_empty() else set()
        )
        fetched_codes = set(str(c) for c in stocks["code"].to_list())

        universe = self._update_existing(universe, fetched_codes, today_str, stocks)

        added_count = self._add_new_codes(
            stocks, existing_codes, fetched_codes, today_str, today,
            fundamentals_fn=fundamentals_fn,
        )
        universe = self.load()

        removed_count = self.trim_to_max(universe, self._data_cfg.get("max_universe_size", 500))
        universe = self.load()

        self.save(universe)

        updated_count = len(fetched_codes & existing_codes)
        return UpdateResult(
            updated=updated_count,
            added=added_count,
            removed=removed_count,
        )

    def _update_existing(
        self,
        universe: pl.DataFrame,
        fetched_codes: set[str],
        today_str: str,
        stocks: pl.DataFrame,
    ) -> pl.DataFrame:
        """既存コードの added_at/source を一括更新して保存。

        Args:
            universe: 現在のuniverse DataFrame
            fetched_codes: APIから取得したコード集合
            today_str: 本日のISO日付文字列
            stocks: API取得の銘柄DataFrame

        Returns:
            更新後のuniverse DataFrame
        """
        if "source" in stocks.columns:
            stock_source = stocks.select(["code", "source"])
            universe = universe.join(stock_source, on="code", how="left")
            universe = universe.with_columns(
                pl.when(pl.col("code").is_in(fetched_codes))
                .then(pl.lit(today_str))
                .otherwise(pl.col("added_at"))
                .alias("added_at")
            )
            universe = universe.with_columns(
                pl.when(pl.col("source_right").is_not_null())
                .then(pl.col("source_right"))
                .otherwise(pl.col("source"))
                .alias("source")
            )
            universe = universe.drop("source_right")
        else:
            universe = universe.with_columns(
                pl.when(pl.col("code").is_in(fetched_codes))
                .then(pl.lit(today_str))
                .otherwise(pl.col("added_at"))
                .alias("added_at")
            )
        self.save(universe)
        return universe

    def _add_new_codes(
        self,
        stocks: pl.DataFrame,
        existing_codes: set[str],
        fetched_codes: set[str],
        today_str: str,
        today: datetime.date,
        fundamentals_fn: Any = None,
    ) -> int:
        """未登録コードを新規追加 + fundamentals保存。

        N+1 saveを避けるため、バッチでDataFrame構築後に1回save。

        Args:
            stocks: API取得の銘柄DataFrame
            existing_codes: 既存コード集合
            fetched_codes: APIから取得したコード集合
            today_str: 本日のISO日付文字列
            today: 本日のdate
            fundamentals_fn: (code, row) -> fund_df のコールバック。
                省略時は fundamentals を保存しない。

        Returns:
            追加した銘柄数
        """
        new_codes = fetched_codes - existing_codes
        if not new_codes:
            return 0

        source_map: dict[str, str] = {}
        if "source" in stocks.columns:
            source_map = dict(
                zip(
                    stocks["code"].cast(str).to_list(),
                    stocks["source"].to_list(),
                )
            )

        new_rows: list[pl.DataFrame] = []
        fund_dfs: list[pl.DataFrame] = []

        for code in sorted(new_codes):
            row_data = stocks.filter(pl.col("code") == code)
            if row_data.is_empty():
                continue
            row = row_data.row(0, named=True)
            row_source = source_map.get(code, "high")

            # sector: stocks にあれば優先、無ければコールバック
            sector = str(row.get("sector", "")) or ""
            new_rows.append(pl.DataFrame({
                "code": [code],
                "name": [row["name"]],
                "sector": sector,
                "source": [row_source],
                "added_at": [today_str],
            }))

            if fundamentals_fn is not None:
                fund_df = fundamentals_fn(code, row, today)
                if fund_df is not None:
                    fund_dfs.append(fund_df)

        if new_rows:
            current = self.load()
            universe = pl.concat([current] + new_rows, how="vertical")
            self.save(universe)

        for fund_df in fund_dfs:
            self._store.save_fundamentals(fund_df)

        if new_codes and fundamentals_fn is not None:
            time.sleep(self._data_cfg.get("request_interval", 1.5))

        return len(new_rows)

    # ------------------------------------------------------------------
    # trim_to_max
    # ------------------------------------------------------------------

    def trim_to_max(self, universe: pl.DataFrame, max_size: int) -> int:
        """universe を max_size に制限。古い added_at から削除。

        Args:
            universe: 現在のuniverse DataFrame
            max_size: 最大行数

        Returns:
            削除した行数
        """
        if len(universe) <= max_size:
            return 0
        n_remove = len(universe) - max_size
        universe = universe.sort("added_at").slice(n_remove)
        self.save(universe)
        return n_remove

    # ------------------------------------------------------------------
    # update_from_source (market別ディスパッチ)
    # ------------------------------------------------------------------

    def update_from_source(self, mode: str = "high", market: str = "jp") -> UpdateResult:
        """kabutan/finviz から universe を更新（market別ディスパッチ）。

        Args:
            mode: "high" / "low" / "all"
            market: "jp" / "us"

        Returns:
            UpdateResult
        """
        if market == "us":
            return self._update_from_finviz(mode)
        return self.update_from_kabutan(mode)

    def _update_from_finviz(self, mode: str = "high") -> UpdateResult:
        """Finvizリストから universe を更新（米国株用）。

        kabutan と同じフローだが、fundamentals取得に yfinance Ticker.info を使用。
        """
        from data.finviz import FinvizScraper

        fs = FinvizScraper(self._store, self._data_cfg)
        stocks = fs.get_stocks(mode)
        if stocks.is_empty():
            return UpdateResult()

        today_str = datetime.date.today().isoformat()
        today = datetime.date.today()

        universe = self.load()
        existing_codes = (
            set(universe["code"].to_list()) if not universe.is_empty() else set()
        )
        fetched_codes = set(str(c) for c in stocks["code"].to_list())

        # 既存コード更新
        universe = self._update_existing(universe, fetched_codes, today_str, stocks)

        # 未登録コード追加（fundamentals = Finvizスクレイプ値）
        def _finviz_fund(code: str, row: Any, today: datetime.date) -> pl.DataFrame | None:
            sector = str(row.get("sector", "Unknown")) or "Unknown"
            market_cap = self._parse_market_cap(str(row.get("market_cap", "")))
            return pl.DataFrame([{
                "symbol": code,
                "sector": sector,
                "market_cap": market_cap,
                "next_earnings_date": None,
                "fetched_at": today,
            }])

        added_count = self._add_new_codes(
            stocks, existing_codes, fetched_codes, today_str, today,
            fundamentals_fn=_finviz_fund,
        )
        universe = self.load()

        # 上限超過 → 削除
        removed_count = self.trim_to_max(universe, self._data_cfg.get("max_universe_size", 500))
        universe = self.load()

        self.save(universe)

        updated_count = len(fetched_codes & existing_codes)
        return UpdateResult(
            updated=updated_count,
            added=added_count,
            removed=removed_count,
        )

    @staticmethod
    def _parse_market_cap(cap_str: str) -> float | None:
        """Finviz market_cap文字列 ("4872.64B", "500.00M") を数値に変換。

        Args:
            cap_str: "4872.64B", "500.00M", "1.50T", "-" 等

        Returns:
            億円換算のfloat、または None
        """
        if not cap_str or cap_str == "-":
            return None
        try:
            cap_str = cap_str.strip()
            if cap_str.endswith("T"):
                return float(cap_str[:-1]) * 1e12
            if cap_str.endswith("B"):
                return float(cap_str[:-1]) * 1e9
            if cap_str.endswith("M"):
                return float(cap_str[:-1]) * 1e6
            return float(cap_str)
        except (ValueError, IndexError):
            return None
