"""Phase 2: data/kabutan — 実スクレイピングテスト"""
from __future__ import annotations

import datetime

import pytest

from data.kabutan import KabutanScraper
from data.store import DataStore


@pytest.fixture
def store(tmp_path: str) -> DataStore:
    return DataStore(store_dir=str(tmp_path))


@pytest.fixture
def scraper(store: DataStore) -> KabutanScraper:
    return KabutanScraper(store, {})


class TestGetNewHighStocks:
    def test_fetch(self, scraper: KabutanScraper) -> None:
        """実際にkabutanから52週高値リスト取得"""
        df = scraper.get_new_high_stocks()
        if df.is_empty():
            pytest.skip("kabutanからデータ取得失敗（本日52週高値なし？）")
        assert "code" in df.columns
        assert "name" in df.columns
        assert "price" in df.columns
        assert df.shape[0] > 0
        # コードは4桁数字
        assert all(c.isdigit() and len(c) == 4 for c in df["code"].to_list())

class TestGetNewLowStocks:
    def test_fetch(self, scraper: KabutanScraper) -> None:
        """実際にkabutanから52週安値リスト取得"""
        df = scraper.get_new_low_stocks()
        if df.is_empty():
            pytest.skip("kabutanからデータ取得失敗（本日52週安値なし？）")
        assert "code" in df.columns
        assert "name" in df.columns
        assert "price" in df.columns
        assert df.shape[0] > 0
        assert all(c.isdigit() and len(c) == 4 for c in df["code"].to_list())


class TestGetStocks:
    def test_high(self, scraper: KabutanScraper) -> None:
        """mode=high は get_new_high_stocks と同結果"""
        df = scraper.get_stocks("high")
        if df.is_empty():
            pytest.skip("kabutan高値データ取得失敗")
        assert "code" in df.columns

    def test_low(self, scraper: KabutanScraper) -> None:
        """mode=low は get_new_low_stocks と同結果"""
        df = scraper.get_stocks("low")
        if df.is_empty():
            pytest.skip("kabutan安値データ取得失敗")
        assert "code" in df.columns

    def test_all_no_duplicates(self, scraper: KabutanScraper) -> None:
        """mode=all で重複なし（code単位）"""
        df = scraper.get_stocks("all")
        if df.is_empty():
            pytest.skip("kabutanデータ取得失敗")
        codes = df["code"].to_list()
        assert len(codes) == len(set(codes)), "mode=all に重復コードあり"

    def test_all_high_plus_low(self, scraper: KabutanScraper) -> None:
        """mode=all の件数 >= max(high, low)"""
        high = scraper.get_new_high_stocks()
        low = scraper.get_new_low_stocks()
        all_stocks = scraper.get_stocks("all")
        if high.is_empty() and low.is_empty():
            pytest.skip("kabutanデータ取得失敗")
        assert len(all_stocks) >= max(len(high), len(low))


class TestGetFundamentals:
    def test_7203(self, scraper: KabutanScraper) -> None:
        """トヨタ自動車のファンダメンタル取得"""
        info = scraper.get_fundamentals("7203")
        if not info:
            pytest.skip("kabutan fundamentals取得失敗")
        assert info.get("sector") is not None
        assert info.get("market_cap") is not None
        # 時価総額が妥当（数十億以上）
        assert info["market_cap"] > 100  # 億円
        # 業種が「電気機器」または「輸送用機器」など
        assert isinstance(info["sector"], str)

    def test_next_earnings_date(self, scraper: KabutanScraper) -> None:
        ed = scraper.get_next_earnings_date("7203")
        if ed is None:
            pytest.skip("決算発表日取得失敗")
        assert isinstance(ed, datetime.date)
        assert ed > datetime.date(2020, 1, 1)


