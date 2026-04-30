"""data/kabutan.py — 株探スクレイピング（新高値銘柄一覧 + 業績）"""
from __future__ import annotations

import datetime
import logging
import re
from typing import Any

import polars as pl
import requests
from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential

from data.store import DataStore

logger = logging.getLogger(__name__)


class KabutanScraper:
    """株探スクレイピング。

    スクレイピング間隔: 1.5秒（tenacityで429/500系をリトライ）。
    kabutan OHLCVは不使用（yfinanceに委譲）。
    """

    BASE_URL = "https://kabutan.jp"

    W52_HIGH_URL = "/warning/record_w52_high_price"
    W52_HIGH_PARAMS = "?market=1&capitalization=-1&dispmode=normal&stc=code&stm=0"
    W52_LOW_URL = "/warning/record_w52_low_price"
    W52_LOW_PARAMS = "?market=1&dispmode=normal&stc=code&stm=0"
    YTD_HIGH_URL = "/warning/?mode=3_3"
    YTD_LOW_URL = "/warning/?mode=3_4"
    KABUKA_URL = "/stock/kabuka?code={symbol}"
    KABUKA_WEEKLY_URL = "/stock/kabuka?code={symbol}&ashi=wek"
    STOCK_URL = "/stock/?code={symbol}"
    FINANCE_URL = "/stock/finance?code={symbol}"

    ETF_CODE_RE = re.compile(r"^\d{4}[A-Z]$")
    ETF_NAME_RE = re.compile(
        r"ＳＰＤＲ|ＩＮＥＴＩ|ＮＥＸＴ|上場|ｉＳ|ＷＴ[Ａ-Ｚ]|"
        r"ＴＯＰＩＸ|日経平均|ＤＡＷ|ＳＯＬ|ＭＳＣＩ|ＦＴＳＥ|ｅＭＡＸ|"
        r"ナスダック|ＮＹダウ|Ｓ＆Ｐ|ＥＴＦ|ＦＡＮＧ|原油|小麦|ニッケル|ガソリン|エナジー|コクピット"
    )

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

    def _fetch_w52_stocks(self, url_path: str, params: str) -> pl.DataFrame:
        """52週高値/安値更新銘柄を全ページ巡回取得。

        Args:
            url_path: URLパス（W52_HIGH_URL or W52_LOW_URL）
            params: クエリパラメータ

        Returns:
            code, name, market, price, change, change_pct, PER, PBR, yield_pct 列の DataFrame
        """
        import time

        all_dfs: list[pl.DataFrame] = []
        page = 1
        while True:
            url = f"{self.BASE_URL}{url_path}{params}&page={page}"
            resp = self._fetch_with_retry(url)
            if resp is None:
                break
            df = self._parse_ranking_table(resp.text)
            if df.is_empty():
                break
            all_dfs.append(df)
            page += 1
            time.sleep(self.interval)

        if not all_dfs:
            return pl.DataFrame()
        return pl.concat(all_dfs)

    def get_new_high_stocks(self, date: str | None = None) -> pl.DataFrame:
        """52週高値更新銘柄一覧（プライム市場限定）。

        Args:
            date: 未使用（当日分のみ表示のため）

        Returns:
            code, name, market, price, change, change_pct, PER, PBR, yield_pct 列の DataFrame
        """
        return self._fetch_w52_stocks(self.W52_HIGH_URL, self.W52_HIGH_PARAMS)

    def get_new_low_stocks(self, date: str | None = None) -> pl.DataFrame:
        """52週安値更新銘柄一覧（プライム市場限定）。

        Args:
            date: 未使用（当日分のみ表示のため）

        Returns:
            code, name, market, price, change, change_pct, PER, PBR, yield_pct 列の DataFrame
        """
        return self._fetch_w52_stocks(self.W52_LOW_URL, self.W52_LOW_PARAMS)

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
        # source判定: highに含まれる→high, それ以外→low
        high_codes = set(high["code"].to_list()) if not high.is_empty() else set()
        return df.with_columns(
            pl.when(pl.col("code").is_in(high_codes))
            .then(pl.lit("high"))
            .otherwise(pl.lit("low"))
            .alias("source")
        )

    def get_year_high_stocks(self, page: int = 1) -> tuple[pl.DataFrame, bool]:
        """年初来高値更新銘柄一覧（ページネーション対応）。

        Args:
            page: ページ番号

        Returns:
            (DataFrame, has_next_page) のタプル
        """
        url = f"{self.BASE_URL}{self.YTD_HIGH_URL}&page={page}"
        resp = self._fetch_with_retry(url)
        if resp is None:
            return pl.DataFrame(), False
        df = self._parse_ranking_table(resp.text)
        soup = BeautifulSoup(resp.text, "html.parser")
        pager = soup.find("div", class_="pager")
        has_next = False
        if pager:
            next_link = pager.find("a", string=re.compile(r"次へ|>"))
            has_next = next_link is not None
        return df, has_next

    def _parse_ranking_table(self, html: str) -> pl.DataFrame:
        """ランキングテーブルをパース。

        構造: [0]td:コード [1]th:銘柄名 [2]td:市場 [3]td:概要icon [4]td:chart icon
              [5]td:株価 [6]td:空 [7]td:前日比 [8]td:前日比% [9]td:news icon
              [10]td:PER [11]td:PBR [12]td:利回り

        Args:
            html: HTML文字列

        Returns:
            パース済みDataFrame
        """
        soup = BeautifulSoup(html, "html.parser")
        tables = soup.find_all("table")
        if len(tables) < 3:
            return pl.DataFrame()

        table = tables[2]
        rows = table.find_all("tr")
        if len(rows) < 2:
            return pl.DataFrame()

        def _float(val: str) -> float | None:
            """数値変換ヘルパー。"""
            val = val.replace(",", "").replace("%", "").strip()
            if val in ("---", "", "-"):
                return None
            try:
                return float(val)
            except ValueError:
                return None

        records: list[dict[str, Any]] = []
        for row in rows[1:]:  # ヘッダー行スキップ
            # 銘柄名が <th scope="row"> でtdとは別タグのため両方取得
            cells = row.find_all(["td", "th"])
            if len(cells) < 13:
                continue
            code = cells[0].get_text(strip=True)
            if not re.match(r"^\d{4}[A-Z]?$", code):
                continue
            if self.ETF_CODE_RE.match(code):
                continue
            name = cells[1].get_text(strip=True)
            if self.ETF_NAME_RE.search(name):
                continue

            records.append({
                "code": code,
                "name": cells[1].get_text(strip=True),
                "market": cells[2].get_text(strip=True),
                "price": _float(cells[5].get_text(strip=True)),
                "change": _float(cells[7].get_text(strip=True)),
                "change_pct": _float(cells[8].get_text(strip=True)),
                "PER": _float(cells[10].get_text(strip=True)),
                "PBR": _float(cells[11].get_text(strip=True)),
                "yield_pct": _float(cells[12].get_text(strip=True)),
            })

        if not records:
            return pl.DataFrame()
        return pl.DataFrame(records)

    def get_fundamentals(self, symbol: str) -> dict[str, Any]:
        """業績データ（業種/時価総額/決算発表日/PER/PBR）。

        Args:
            symbol: 銘柄コード

        Returns:
            データ辞書
        """
        url = f"{self.BASE_URL}{self.STOCK_URL.format(symbol=symbol)}"
        resp = self._fetch_with_retry(url)
        if resp is None:
            return {}
        return self._parse_stock_info(resp.text)

    def get_next_earnings_date(self, symbol: str) -> datetime.date | None:
        """次回決算発表日を取得。

        Args:
            symbol: 銘柄コード

        Returns:
            決算発表日、不明なら None
        """
        info = self.get_fundamentals(symbol)
        return info.get("next_earnings_date")

    def _parse_stock_info(self, html: str) -> dict[str, Any]:
        """基本情報HTMLから正規表現で抽出（div.stockinfo_pts_h を対象）。

        Args:
            html: /stock/?code={symbol} のHTML

        Returns:
            抽出結果の辞書
        """
        soup = BeautifulSoup(html, "html.parser")
        info_div = soup.find("div", class_="stockinfo_pts_h")
        text = info_div.get_text(strip=True) if info_div else ""

        if not text:
            return {}

        # 業種（div.stockinfo_pts_h内は "業績輸送用機器単位..." 形式）
        sector_match = re.search(r"業績\s*([^\d]+?)(?:単位|\d)", text)
        sector = sector_match.group(1).strip() if sector_match else None

        earnings_match = re.search(r"決算発表予定日\s*(\d{4}/\d{1,2}/\d{1,2})", text)
        next_earnings_date: datetime.date | None = None
        if earnings_match:
            try:
                next_earnings_date = datetime.datetime.strptime(
                    earnings_match.group(1), "%Y/%m/%d"
                ).date()
            except ValueError:
                next_earnings_date = None

        cap_match = re.search(r"時価総額\s*([0-9,.]+兆?[0-9,.]*億?円)", text)
        market_cap: float | None = None
        if cap_match:
            cap_str = cap_match.group(1).replace(",", "").replace("円", "")
            if "兆" in cap_str:
                cap_str = cap_str.replace("兆", "")
                if "億" in cap_str:
                    cap_str = cap_str.replace("億", "")
                    market_cap = float(cap_str) * 10000 + float(cap_str) * 0
                else:
                    market_cap = float(cap_str) * 10000
            elif "億" in cap_str:
                cap_str = cap_str.replace("億", "")
                market_cap = float(cap_str)

        per_match = re.search(r"PER\s*([\d.]+)倍", text)
        per = float(per_match.group(1)) if per_match else None

        pbr_match = re.search(r"PBR\s*([\d.]+)倍", text)
        pbr = float(pbr_match.group(1)) if pbr_match else None

        return {
            "sector": sector,
            "market_cap": market_cap,
            "next_earnings_date": next_earnings_date,
            "PER": per,
            "PBR": pbr,
        }

    def get_new_candidates(self, existing_codes: set[str]) -> pl.DataFrame:
        """新高値リストから未登録銘柄を抽出（fundamentals込）。

        処理:
            1. get_new_high_stocks() 呼出
            2. existing_codes にない code のみフィルタ
            3. 各候補の fundamentals を取得（sector, market_cap, next_earnings_date）
            4. code, name, sector, market_cap, next_earnings_date の DataFrame を返す

        Args:
            existing_codes: 既存 universe の code 集合

        Returns:
            未登録銘柄の DataFrame（空の場合は空 DataFrame）
        """
        import time

        new_highs = self.get_new_high_stocks()
        if new_highs.is_empty():
            return pl.DataFrame()

        candidates = new_highs.filter(~pl.col("code").is_in(existing_codes))
        if candidates.is_empty():
            return pl.DataFrame()

        records: list[dict[str, object]] = []
        for row in candidates.iter_rows(named=True):
            code: str = row["code"]
            fund = self.get_fundamentals(code)
            sector = fund.get("sector") or "不明"
            market_cap = fund.get("market_cap")
            next_ed = fund.get("next_earnings_date")
            records.append({
                "code": code,
                "name": row["name"],
                "sector": sector,
                "market_cap": market_cap,
                "next_earnings_date": next_ed,
            })
            time.sleep(self.interval)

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
            logger.warning("request failed: %s — %s", url, e)
            raise
