"""tests/test_data/test_finviz — FinvizScraper テスト"""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import polars as pl
import pytest

from data.finviz import FinvizScraper
from data.store import DataStore


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

FINVIZ_HTML_2ROWS = """
<table class="screener_table">
<tr><th>No.</th><th>Ticker</th><th>Company</th><th>Sector</th><th>Industry</th>
<th>Country</th><th>Market Cap</th><th>P/E</th><th>Price</th><th>Change</th><th>Volume</th></tr>
<tr><td>1</td><td>AAPL</td><td>Apple Inc</td><td>Technology</td><td>Consumer Electronics</td>
<td>USA</td><td>4000.83B</td><td>34.48</td><td>272.52</td><td>0.87%</td><td>38,724,075</td></tr>
<tr><td>2</td><td>MSFT</td><td>Microsoft Corp</td><td>Technology</td><td>Software - Infrastructure</td>
<td>USA</td><td>2989.56B</td><td>25.19</td><td>402.60</td><td>-5.15%</td><td>20,509,280</td></tr>
</table>
"""


def _make_response(html: str) -> MagicMock:
    """モック用 Response オブジェクト生成。"""
    resp = MagicMock()
    resp.text = html
    resp.raise_for_status = MagicMock()
    return resp


@pytest.fixture
def store(tmp_path: str) -> DataStore:
    return DataStore(store_dir=str(tmp_path))


@pytest.fixture
def config() -> dict[str, Any]:
    return {"request_interval": 0.0, "retry": {"stop_after_attempt": 1}}


@pytest.fixture
def scraper(store: DataStore, config: dict[str, Any]) -> FinvizScraper:
    return FinvizScraper(store, config)


# ---------------------------------------------------------------------------
# _parse_screener_table 単体テスト
# ---------------------------------------------------------------------------


class TestParseScreenerTable:
    """HTML → DataFrame パース。"""

    def test_parse_screener_table(self, scraper: FinvizScraper) -> None:
        """2行のテーブル → 2行パース、列数・値確認。"""
        df = scraper._parse_screener_table(FINVIZ_HTML_2ROWS)

        assert df.height == 2
        assert df.width == 10
        expected_cols = [
            "code", "name", "sector", "industry", "country",
            "market_cap", "pe", "price", "change_pct", "volume",
        ]
        assert df.columns == expected_cols

        row0 = df.row(0)
        assert row0 == (
            "AAPL", "Apple Inc", "Technology", "Consumer Electronics",
            "USA", "4000.83B", "34.48", "272.52", "0.87%", "38,724,075",
        )
        row1 = df.row(1)
        assert row1 == (
            "MSFT", "Microsoft Corp", "Technology", "Software - Infrastructure",
            "USA", "2989.56B", "25.19", "402.60", "-5.15%", "20,509,280",
        )

    def test_parse_empty_table(self, scraper: FinvizScraper) -> None:
        """空HTML → 空DataFrame。"""
        df = scraper._parse_screener_table("<html><body></body></html>")
        assert df.is_empty()

    def test_parse_table_header_only(self, scraper: FinvizScraper) -> None:
        """ヘッダーのみ → 空DataFrame。"""
        html = """
        <table class="screener_table">
        <tr><th>No.</th><th>Ticker</th><th>Company</th><th>Sector</th><th>Industry</th>
        <th>Country</th><th>Market Cap</th><th>P/E</th><th>Price</th><th>Change</th><th>Volume</th></tr>
        </table>
        """
        df = scraper._parse_screener_table(html)
        assert df.is_empty()

    def test_parse_table_missing_cells(self, scraper: FinvizScraper) -> None:
        """td不足行 → スキップ。"""
        html = """
        <table class="screener_table">
        <tr><th>No.</th><th>Ticker</th><th>Company</th><th>Sector</th><th>Industry</th>
        <th>Country</th><th>Market Cap</th><th>P/E</th><th>Price</th><th>Change</th><th>Volume</th></tr>
        <tr><td>1</td><td>AAPL</td></tr>
        <tr><td>2</td><td>MSFT</td><td>Microsoft Corp</td><td>Technology</td><td>Software - Infrastructure</td>
        <td>USA</td><td>2989.56B</td><td>25.19</td><td>402.60</td><td>-5.15%</td><td>20,509,280</td></tr>
        </table>
        """
        df = scraper._parse_screener_table(html)
        assert df.height == 1
        assert df.row(0, named=True)["code"] == "MSFT"


# ---------------------------------------------------------------------------
# get_stocks テスト（_fetch_stocks をモック）
# ---------------------------------------------------------------------------


def _mock_fetch_stocks(
    scraper: FinvizScraper,
    high_html: str | None,
    low_html: str | None,
) -> None:
    """_fetch_stocks をパッチして固定HTMLを返すよう設定。"""

    def _fetch_side_effect(signal: str) -> pl.DataFrame:
        if signal == "ta_newhigh":
            if high_html:
                return scraper._parse_screener_table(high_html)
            return pl.DataFrame()
        if signal == "ta_newlow":
            if low_html:
                return scraper._parse_screener_table(low_html)
            return pl.DataFrame()
        return pl.DataFrame()

    scraper._fetch_stocks = MagicMock(side_effect=_fetch_side_effect)


class TestGetStocks:
    """get_stocks(mode) の source 列・結合・重複排除。"""

    def test_get_stocks_high(self, scraper: FinvizScraper) -> None:
        """mode="high" → source="high"。"""
        _mock_fetch_stocks(scraper, FINVIZ_HTML_2ROWS, None)

        df = scraper.get_stocks("high")

        assert df.height == 2
        assert "source" in df.columns
        assert df["source"].to_list() == ["high", "high"]

    def test_get_stocks_low(self, scraper: FinvizScraper) -> None:
        """mode="low" → source="low"。"""
        _mock_fetch_stocks(scraper, None, FINVIZ_HTML_2ROWS)

        df = scraper.get_stocks("low")

        assert df.height == 2
        assert "source" in df.columns
        assert df["source"].to_list() == ["low", "low"]

    def test_get_stocks_all(self, scraper: FinvizScraper) -> None:
        """mode="all" → high + low 結合、source列付与。"""
        high_html = """
        <table class="screener_table">
        <tr><th>No.</th><th>Ticker</th><th>Company</th><th>Sector</th><th>Industry</th>
        <th>Country</th><th>Market Cap</th><th>P/E</th><th>Price</th><th>Change</th><th>Volume</th></tr>
        <tr><td>1</td><td>AAPL</td><td>Apple Inc</td><td>Technology</td><td>Consumer Electronics</td>
        <td>USA</td><td>4000.83B</td><td>34.48</td><td>272.52</td><td>0.87%</td><td>38,724,075</td></tr>
        </table>
        """
        low_html = """
        <table class="screener_table">
        <tr><th>No.</th><th>Ticker</th><th>Company</th><th>Sector</th><th>Industry</th>
        <th>Country</th><th>Market Cap</th><th>P/E</th><th>Price</th><th>Change</th><th>Volume</th></tr>
        <tr><td>1</td><td>GOOG</td><td>Alphabet Inc</td><td>Technology</td><td>Internet Content</td>
        <td>USA</td><td>2100.00B</td><td>22.50</td><td>175.30</td><td>1.20%</td><td>15,000,000</td></tr>
        </table>
        """
        _mock_fetch_stocks(scraper, high_html, low_html)

        df = scraper.get_stocks("all")

        assert df.height == 2
        assert "source" in df.columns
        sources = df["source"].to_list()
        assert "high" in sources
        assert "low" in sources
        codes = df["code"].to_list()
        assert "AAPL" in codes
        assert "GOOG" in codes

    def test_get_stocks_all_dedup(self, scraper: FinvizScraper) -> None:
        """high/low 両方に AAPL → high優先で1行のみ。"""
        _mock_fetch_stocks(scraper, FINVIZ_HTML_2ROWS, FINVIZ_HTML_2ROWS)

        df = scraper.get_stocks("all")

        aapl_rows = df.filter(pl.col("code") == "AAPL")
        assert aapl_rows.height == 1
        assert aapl_rows["source"].item() == "high"

        msft_rows = df.filter(pl.col("code") == "MSFT")
        assert msft_rows.height == 1
        assert msft_rows["source"].item() == "high"

    def test_get_stocks_empty(self, scraper: FinvizScraper) -> None:
        """空データ → 空DataFrame。"""
        _mock_fetch_stocks(scraper, None, None)

        df = scraper.get_stocks("all")
        assert df.is_empty()

    def test_get_stocks_high_empty(self, scraper: FinvizScraper) -> None:
        """high空、lowあり → lowのみ返却。"""
        _mock_fetch_stocks(scraper, None, FINVIZ_HTML_2ROWS)

        df = scraper.get_stocks("all")

        assert df.height == 2
        assert df["source"].to_list() == ["low", "low"]


# ---------------------------------------------------------------------------
# _fetch_stocks ページネーションテスト
# ---------------------------------------------------------------------------


class TestFetchStocksPagination:
    """_fetch_stocks のページネーション動作。"""

    def test_single_page(
        self, scraper: FinvizScraper,
    ) -> None:
        """1ページ分 → 2行。"""
        resp = _make_response(FINVIZ_HTML_2ROWS)

        with patch("data.finviz.fetch_with_retry", return_value=resp):
            df = scraper._fetch_stocks("ta_newhigh")

        assert df.height == 2

    def test_multi_page(
        self, scraper: FinvizScraper,
    ) -> None:
        """2ページ → 4行。fixture 2行 = PAGE_SIZE なので次ページも取得。"""
        resp = _make_response(FINVIZ_HTML_2ROWS)
        call_count = 0

        def side_effect(session: object, url: str, *, label: str = "", timeout: int = 30) -> MagicMock | None:
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                return resp
            return None

        with (
            patch("data.finviz.fetch_with_retry", side_effect=side_effect),
            patch.object(scraper, "PAGE_SIZE", 2),
        ):
            df = scraper._fetch_stocks("ta_newhigh")

        assert df.height == 4
        assert call_count == 3

    def test_empty_response(
        self, scraper: FinvizScraper,
    ) -> None:
        """空レスポンス → 空DataFrame。"""
        resp = _make_response("<html></html>")

        with patch("data.finviz.fetch_with_retry", return_value=resp):
            df = scraper._fetch_stocks("ta_newhigh")

        assert df.is_empty()

    def test_none_response(
        self, scraper: FinvizScraper,
    ) -> None:
        """fetch_with_retry が None → 空DataFrame。"""
        with patch("data.finviz.fetch_with_retry", return_value=None):
            df = scraper._fetch_stocks("ta_newhigh")

        assert df.is_empty()


# ---------------------------------------------------------------------------
# _build_url テスト
# ---------------------------------------------------------------------------


class TestBuildUrl:
    """URL構築確認。"""

    def test_new_high_url(self, scraper: FinvizScraper) -> None:
        url = scraper._build_url("ta_newhigh", 1)
        assert "ta_newhigh" in url
        assert "r=1" in url

    def test_new_low_url(self, scraper: FinvizScraper) -> None:
        url = scraper._build_url("ta_newlow", 21)
        assert "ta_newlow" in url
        assert "r=21" in url

    def test_base_url(self, scraper: FinvizScraper) -> None:
        url = scraper._build_url("ta_newhigh", 1)
        assert url.startswith(FinvizScraper.BASE_URL)


# ---------------------------------------------------------------------------
# change_pct dtype テスト
# ---------------------------------------------------------------------------


class TestChangePctDtype:
    def test_change_pct_is_string(self, store: DataStore, tmp_path: str) -> None:
        """change_pct 列は文字列型であること（%記号保持）。"""
        scraper = FinvizScraper(store, {})
        resp = _make_response(FINVIZ_HTML_2ROWS)
        df = scraper._parse_screener_table(resp.text)
        assert df["change_pct"].dtype == pl.String
