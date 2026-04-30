"""data/vi.py — 日経VI（ボラティリティ指数）取得 — 日経公式CSV"""
from __future__ import annotations

import csv
import datetime
import io
import logging
from typing import Any

import polars as pl
import requests

from data.store import DataStore

logger = logging.getLogger(__name__)


class NikkeiVIFetcher:
    """日経VI（日経225ボラティリティ指数）取得。

    データソース: https://indexes.nikkei.co.jp/nkave/historical/
    - 日次CSV: 2023/01/04〜現在（約3年）
    - 月次CSV: 2016/01〜現在（約10年）
    - エンコーディング: Shift-JIS
    - 最終行に著作権文言あり（除去必須）
    """

    DAILY_URL = (
        "https://indexes.nikkei.co.jp/nkave/historical/"
        "nikkei_stock_average_vi_daily_jp.csv"
    )
    MONTHLY_URL = (
        "https://indexes.nikkei.co.jp/nkave/historical/"
        "nikkei_stock_average_vi_monthly_jp.csv"
    )

    def __init__(self, store: DataStore) -> None:
        """初期化。

        Args:
            store: DataStore インスタンス
        """
        self.store = store

    def _fetch_csv(self, url: str) -> str:
        """HTTP GET でCSVテキストを取得（Shift-JISデコード）。

        日経公式CSVは Shift-JIS だが、requests が自動検出で失敗するため
        明示的に shift-jis デコードする。

        Args:
            url: CSV URL

        Returns:
            CSV文字列（UTF-8 デコード済み）
        """
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        # resp.text は自動検出エンコーディング（ISO-8859-1）で誤デコードする
        # → Content bytes を shift-jis で明示デコード
        try:
            return resp.content.decode("shift-jis")
        except (UnicodeDecodeError, LookupError):
            return resp.content.decode("cp932")

    def get_daily_vi(self) -> pl.DataFrame:
        """日次VI取得 → Polars DataFrame。

        キャッシュ: store に vi_daily.parquet が存在すればAPI呼出なし。

        Returns:
            Date, Close, Open, High, Low 列の DataFrame
        """
        cached = self.store._read("vi")
        if not cached.is_empty():
            return cached

        raw = self._fetch_csv(self.DAILY_URL)
        df = self._parse_daily_csv(raw)
        if df.is_empty():
            return pl.DataFrame()

        self.store.save("vi", df)
        return df

    def get_monthly_vi(self) -> pl.DataFrame:
        """月次VI取得（長期分析用）。

        Returns:
            Date, Close 列の DataFrame
        """
        cached = self.store._read("vi_monthly")
        if not cached.is_empty():
            return cached

        raw = self._fetch_csv(self.MONTHLY_URL)
        df = self._parse_monthly_csv(raw)
        if df.is_empty():
            return pl.DataFrame()

        self.store.save("vi_monthly", df)
        return df

    def get_vi_for_period(self, start: str, end: str) -> pl.DataFrame:
        """指定期間のVI抽出。

        - start >= "2023-01-04": 日次CSVから取得
        - start < "2023-01-04": 月次CSVを使用

        Args:
            start: 開始日（YYYY-MM-DD）
            end: 終了日（YYYY-MM-DD）

        Returns:
            Date, Close 列の DataFrame
        """
        threshold = datetime.date(2023, 1, 4)
        start_dt = datetime.date.fromisoformat(start)

        if start_dt >= threshold:
            df = self.get_daily_vi()
        else:
            df = self.get_monthly_vi()

        if df.is_empty():
            return pl.DataFrame()

        start_dt = datetime.date.fromisoformat(start)
        end_dt = datetime.date.fromisoformat(end)

        # 日次・月次共に "Close" 列を期待
        cols = [c for c in ["Date", "Close"] if c in df.columns]
        return (
            df.select(cols)
            .filter((pl.col("Date") >= start_dt) & (pl.col("Date") <= end_dt))
            .sort("Date")
        )

    def _parse_daily_csv(self, raw: str) -> pl.DataFrame:
        """日次CSVテキストをパース。

        著作権行（非CSV行）を除去して Polars に変換。

        Args:
            raw: CSV文字列（Shift-JIS）

        Returns:
            Date, Close, Open, High, Low 列の DataFrame
        """
        lines = self._strip_non_csv_lines(raw)
        if not lines:
            return pl.DataFrame()

        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        records: list[dict[str, Any]] = []
        for row in reader:
            date_str = row.get("データ日付", row.get("日付", "")).strip()
            if not date_str:
                continue
            try:
                date = datetime.datetime.strptime(date_str, "%Y/%m/%d").date()
            except ValueError:
                continue
            records.append({
                "Date": date,
                "Close": self._to_float(row.get("終値")),
                "Open": self._to_float(row.get("始値")),
                "High": self._to_float(row.get("高値")),
                "Low": self._to_float(row.get("安値")),
            })

        if not records:
            return pl.DataFrame()
        return pl.DataFrame(records).sort("Date")

    def _parse_monthly_csv(self, raw: str) -> pl.DataFrame:
        """月次CSVテキストをパース。

        Args:
            raw: CSV文字列（Shift-JIS）

        Returns:
            Date, Close 列の DataFrame
        """
        lines = self._strip_non_csv_lines(raw)
        if not lines:
            return pl.DataFrame()

        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        records: list[dict[str, Any]] = []
        for row in reader:
            date_str = row.get("データ日付", row.get("日付", "")).strip()
            if not date_str:
                continue
            try:
                date = datetime.datetime.strptime(date_str, "%Y/%m/%d").date()
            except ValueError:
                continue
            records.append({
                "Date": date,
                "Close": self._to_float(row.get("終値")),
            })

        if not records:
            return pl.DataFrame()
        return pl.DataFrame(records).sort("Date")

    @staticmethod
    def _strip_non_csv_lines(text: str) -> list[str]:
        """著作権行等の非CSV行を除去。

        ヘッダー行（日付,〜）で始まる行以降のみを保持。

        Args:
            text: 生CSVテキスト

        Returns:
            有効なCSV行のリスト
        """
        lines = text.strip().splitlines()
        valid: list[str] = []
        header_found = False
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if not header_found and "日付" in stripped:
                header_found = True
                valid.append(stripped)
                continue
            if header_found:
                # カンマ区切りでデータ行か確認
                if "," in stripped:
                    valid.append(stripped)
        return valid

    @staticmethod
    def _to_float(val: str | None) -> float | None:
        """文字列を float に変換。

        Args:
            val: 変換対象

        Returns:
            float、変換失敗時は None
        """
        if val is None:
            return None
        val = val.strip().replace(",", "")
        if not val:
            return None
        try:
            return float(val)
        except ValueError:
            return None
