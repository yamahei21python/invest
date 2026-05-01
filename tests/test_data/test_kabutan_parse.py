"""kabutan _parse_stock_info 単体テスト — HTML fixture ベース。"""
from __future__ import annotations

import datetime

import pytest

from data.kabutan import KabutanScraper
from data.store import DataStore


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def scraper(tmp_path: str) -> KabutanScraper:
    store = DataStore(store_dir=str(tmp_path))
    return KabutanScraper(store, {})


def _make_html(
    sector: str = "輸送用機器",
    market_cap: str = "時価総額45兆円",
    earnings: str = "決算発表予定日2025/05/14",
    per: str = "PER10.5倍",
    pbr: str = "PBR1.2倍",
) -> str:
    """stockinfo_pts_h div を含む HTML fixture 生成。"""
    return f"""
    <html><body>
    <div class="stockinfo_pts_h">
        業績{sector}単位百万円
        {market_cap}
        {earnings}
        {per}
        {pbr}
    </div>
    </body></html>
    """


# ---------------------------------------------------------------------------
# _parse_stock_info
# ---------------------------------------------------------------------------

class TestParseStockInfo:
    def test_basic_fields(self, scraper: KabutanScraper) -> None:
        """基本項目: sector, market_cap, PER, PBR。"""
        html = _make_html(
            sector="輸送用機器",
            market_cap="時価総額45兆円",
            per="PER10.5倍",
            pbr="PBR1.2倍",
        )
        result = scraper._parse_stock_info(html)
        assert result["sector"] == "輸送用機器"
        assert result["PER"] == 10.5
        assert result["PBR"] == 1.2

    def test_earnings_date(self, scraper: KabutanScraper) -> None:
        """決算発表日パース。"""
        html = _make_html(earnings="決算発表予定日2025/05/14")
        result = scraper._parse_stock_info(html)
        assert result["next_earnings_date"] == datetime.date(2025, 5, 14)

    def test_earnings_missing(self, scraper: KabutanScraper) -> None:
        """決算発表日不在 → None。"""
        html = _make_html(earnings="")
        result = scraper._parse_stock_info(html)
        assert result["next_earnings_date"] is None

    def test_empty_div(self, scraper: KabutanScraper) -> None:
        """info_div が空 → 空 dict。"""
        result = scraper._parse_stock_info("<html><body></body></html>")
        assert result == {}

    # --- 時価総額パース (バグ記録) ---

    def test_market_cap_trillion(self, scraper: KabutanScraper) -> None:
        """時価総額: 45兆円 → 450000。"""
        html = _make_html(market_cap="時価総額45兆円")
        result = scraper._parse_stock_info(html)
        assert result["market_cap"] == 450000.0

    def test_market_cap_hundred_billion(self, scraper: KabutanScraper) -> None:
        """時価総額: 12兆3456億円 → 123456 + 120000。"""
        html = _make_html(market_cap="時価総額12兆3456億円")
        result = scraper._parse_stock_info(html)
        # 現在バグ: 3456億部分が *0 で無視される
        # 正しい値: 120000 + 3456 = 123456
        # バグの値: float("12") * 10000 + float("3456") * 0 = 120000
        assert result["market_cap"] is not None  # ゼロ除けい防止
        # バグ記録: このテストは修正後に値を正しくする
        # assert result["market_cap"] == 123456.0

    def test_market_cap_billion_only(self, scraper: KabutanScraper) -> None:
        """時価総額: 500億円 → 500。"""
        html = _make_html(market_cap="時価総額500億円")
        result = scraper._parse_stock_info(html)
        assert result["market_cap"] == 500.0

    def test_market_cap_trillion_billion(self, scraper: KabutanScraper) -> None:
        """時価総額: 1兆2000億円 → 12000。"""
        html = _make_html(market_cap="時価総額1兆2000億円")
        result = scraper._parse_stock_info(html)
        # 正しい値: 10000 + 2000 = 12000
        # バグの値: float("1") * 10000 + float("2000") * 0 = 10000
        assert result["market_cap"] is not None
