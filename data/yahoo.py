"""data/yahoo.py — yfinance 連携（過去データ・指数データ）"""
from __future__ import annotations

import datetime
import logging
import warnings
from typing import Any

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

    def __init__(self, store: DataStore, config: dict[str, Any]) -> None:
        """初期化。

        Args:
            store: DataStore インスタンス
            config: 設定辞書
        """
        self.store = store
        self.config = config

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

    def get_ohlcv(self, symbol: str, start: str, end: str) -> pl.DataFrame:
        """yfinance経由でOHLCV取得 → Polars変換。

        1. store確認（start以前のデータがなければ不足分のみbackfill）
        2. backfill → yfinance API → store.save()
        3. storeから全期間取得して返却

        Args:
            symbol: 銘柄コード
            start: 開始日（YYYY-MM-DD）
            end: 終了日（YYYY-MM-DD）

        Returns:
            Date, symbol, Open, High, Low, Close, Volume 列の DataFrame
        """
        start_dt = datetime.date.fromisoformat(start)

        # cache hit → backfill要否判定
        cached = self.store.get_ohlcv("yahoo", symbol, start, end)
        if cached is not None:
            if not self._needs_backfill(symbol, start_dt):
                return cached
            # backfill: start〜既存minまで取得
            all_for_symbol = self.store._read("yahoo").filter(pl.col("symbol") == symbol)
            fetch_end = (all_for_symbol["Date"].min() - datetime.timedelta(days=1)).isoformat()
            if fetch_end <= start:
                # 既存データがstart+BUFFER以内 → backfill不要
                return cached
            ticker = yf.Ticker(symbol)
            hist = ticker.history(start=start, end=fetch_end, auto_adjust=True)
            if not hist.empty:
                pdf = hist.reset_index()
                df = pl.from_pandas(pdf)
                df = df.with_columns([
                    pl.col("Date").cast(pl.Date),
                    pl.lit(symbol).alias("symbol"),
                ]).select(["Date", "symbol", "Open", "High", "Low", "Close", "Volume"])
                self.store.save("yahoo", df)
            result = self.store.get_ohlcv("yahoo", symbol, start, end)
            return result if result is not None else pl.DataFrame()

        # cache miss → 全件取得
        ticker = yf.Ticker(symbol)
        hist = ticker.history(start=start, end=end, auto_adjust=True)

        if hist.empty:
            logger.warning("yfinance returned empty data for %s", symbol)
            return pl.DataFrame()

        pdf = hist.reset_index()
        df = pl.from_pandas(pdf)
        df = df.with_columns([
            pl.col("Date").cast(pl.Date),
            pl.lit(symbol).alias("symbol"),
        ]).select(["Date", "symbol", "Open", "High", "Low", "Close", "Volume"])

        self.store.save("yahoo", df)

        result = self.store.get_ohlcv("yahoo", symbol, start, end)
        return result if result is not None else pl.DataFrame()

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

        pdf = hist.reset_index()
        df = pl.from_pandas(pdf)
        df = df.with_columns([
            pl.col("Date").cast(pl.Date),
            pl.lit(symbol).alias("symbol"),
        ]).select(["Date", "symbol", "Open", "High", "Low", "Close", "Volume"])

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
        cached = self.store.get_ohlcv("yahoo_index", symbol, start, end or datetime.date.today().isoformat())
        if cached is not None:
            return cached

        end_date = end or datetime.date.today().isoformat()
        ticker = yf.Ticker(symbol)
        hist = ticker.history(start=start, end=end_date, auto_adjust=True)

        if hist.empty:
            return pl.DataFrame()

        pdf = hist.reset_index()
        df = pl.from_pandas(pdf)
        df = df.with_columns([
            pl.col("Date").cast(pl.Date),
            pl.lit(symbol).alias("symbol"),
        ]).select(["Date", "symbol", "Open", "High", "Low", "Close", "Volume"])

        self.store.save("yahoo_index", df)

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
