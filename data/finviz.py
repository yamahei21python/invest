"""data/finviz.py — Finvizスクレイピング（米国株52週高安リスト）"""
from __future__ import annotations

import logging
import time
from typing import Any

import polars as pl
import requests
from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential

from data.store import DataStore

logger = logging.getLogger(__name__)


class FinvizScraper:
    """Finvizスクレイパー — 米国株52週高値/安値リスト取得。

    スクレイピング間隔: 1.5秒（configurable）。
    tenacityで429/500系をリトライ。
    """

    BASE_URL = "https://finviz.com/screener.ashx"
    PAGE_SIZE = 20

    def __init__(self, store: DataStore, config: dict[str, Any]) -> None:
        """初期化。

        Args:
            store: DataStore インスタンス
            config: 設定辞書（request_interval, retry 等）
        """
        self.store = store
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        })
        self.interval: float = config.get("request_interval", 1.5)
        retry_cfg = config.get("retry", {})
        self.max_retries: int = retry_cfg.get("stop_after_attempt", 5)

    def _build_url(self, signal: str, offset: int) -> str:
        """Finviz URL構築。

        Args:
            signal: "ta_newhigh" or "ta_newlow"
            offset: ページオフセット（0, 20, 40...）

        Returns:
            完全URL
        """
        return (
            f"{self.BASE_URL}"
            f"?v=111&s={signal}&f=sh_type_o&ft=4"
            f"&o=-marketcap&r={offset}"
        )

    def get_new_high_stocks(self) -> pl.DataFrame:
        """52週高値更新銘柄一覧（米国株、ETF除外）。

        Returns:
            code, name, sector, industry, country, market_cap,
            pe, price, change_pct, volume 列の DataFrame
        """
        return self._fetch_stocks("ta_newhigh")

    def get_new_low_stocks(self) -> pl.DataFrame:
        """52週安値更新銘柄一覧（米国株、ETF除外）。

        Returns:
            code, name, sector, industry, country, market_cap,
            pe, price, change_pct, volume 列の DataFrame
        """
        return self._fetch_stocks("ta_newlow")

    def get_stocks(self, mode: str = "high") -> pl.DataFrame:
        """52週高値/安値銘柄一覧取得。

        Args:
            mode: "high" / "low" / "all"

        Returns:
            銘柄リストDataFrame（source列含む）。all時は重複排除（code単位、high優先）。
        """
        if mode == "high":
            df = self.get_new_high_stocks()
            if not df.is_empty():
                return df.with_columns(pl.lit("high").alias("source"))
            return df
        if mode == "low":
            df = self.get_new_low_stocks()
            if not df.is_empty():
                return df.with_columns(pl.lit("low").alias("source"))
            return df
        # all: high優先で重複排除
        high = self.get_new_high_stocks()
        low = self.get_new_low_stocks()
        if high.is_empty():
            df = low
        elif low.is_empty():
            df = high
        else:
            df = pl.concat([high, low]).unique(subset=["code"], keep="first")
        if df.is_empty():
            return df
        high_codes = set(high["code"].to_list()) if not high.is_empty() else set()
        return df.with_columns(
            pl.when(pl.col("code").is_in(high_codes))
            .then(pl.lit("high"))
            .otherwise(pl.lit("low"))
            .alias("source")
        )

    def _fetch_stocks(self, signal: str) -> pl.DataFrame:
        """Finvizページネーション巡回。

        Args:
            signal: "ta_newhigh" or "ta_newlow"

        Returns:
            銘柄リストDataFrame
        """
        all_dfs: list[pl.DataFrame] = []
        offset = 1  # Finviz は r=1 が先頭
        is_first = True

        while True:
            url = self._build_url(signal, offset)
            resp = self._fetch_with_retry(url)
            if resp is None:
                break
            df = self._parse_screener_table(resp.text)
            if df.is_empty():
                break
            all_dfs.append(df)
            # 20行未満 → 最終ページ
            if df.height < self.PAGE_SIZE:
                break
            offset += self.PAGE_SIZE
            if not is_first:
                time.sleep(self.interval)
            is_first = False

        if not all_dfs:
            return pl.DataFrame()
        return pl.concat(all_dfs)

    def _parse_screener_table(self, html: str) -> pl.DataFrame:
        """screener_table をパース。

        11列構造:
            [0] No. [1] Ticker [2] Company [3] Sector [4] Industry
            [5] Country [6] Market Cap [7] P/E [8] Price
            [9] Change [10] Volume

        Args:
            html: HTML文字列

        Returns:
            パース済みDataFrame
        """
        soup = BeautifulSoup(html, "html.parser")
        table = soup.find("table", class_="screener_table")
        if table is None:
            return pl.DataFrame()

        rows = table.find_all("tr")
        if len(rows) < 2:
            return pl.DataFrame()

        records: list[dict[str, Any]] = []
        for row in rows[1:]:
            cells = row.find_all("td")
            if len(cells) < 11:
                continue
            ticker = cells[1].get_text(strip=True)
            if not ticker:
                continue

            records.append({
                "code": ticker,
                "name": cells[2].get_text(strip=True),
                "sector": cells[3].get_text(strip=True),
                "industry": cells[4].get_text(strip=True),
                "country": cells[5].get_text(strip=True),
                "market_cap": cells[6].get_text(strip=True),
                "pe": cells[7].get_text(strip=True),
                "price": cells[8].get_text(strip=True),
                "change_pct": cells[9].get_text(strip=True),
                "volume": cells[10].get_text(strip=True),
            })

        if not records:
            return pl.DataFrame()
        return pl.DataFrame(records)

    @retry(
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry_error_callback=lambda _: None,
    )
    def _fetch_with_retry(self, url: str) -> requests.Response | None:
        """tenacityで429/500系をリトライ。

        Args:
            url: リクエストURL

        Returns:
            Response、全失敗時は None
        """
        try:
            resp = self.session.get(url, timeout=30)
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            logger.warning("finviz request failed: %s — %s", url, e)
            raise
