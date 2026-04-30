"""tests/test_data/test_vi.py"""
from __future__ import annotations
import pytest
import polars as pl
from data.vi import NikkeiVIFetcher
from data.store import DataStore

@pytest.fixture
def store(tmp_path):
    return DataStore(store_dir=str(tmp_path / "store"))

class TestNikkeiVI:
    SAMPLE_DAILY_CSV = """日付,始値,高値,安値,終値
2023/01/04,25.00,26.50,24.50,25.50
2023/01/05,25.50,27.00,25.00,26.00
2023/01/06,26.00,26.50,24.00,24.50
"""

    SAMPLE_MONTHLY_CSV = """日付,終値
2016/01/29,22.00
2016/02/29,21.50
2016/03/31,20.00
"""

    def test_parse_daily_csv(self, mocker, store):
        mocker.patch("requests.get", return_value=mocker.Mock(status_code=200, content=self.SAMPLE_DAILY_CSV.encode("shift-jis"), text=self.SAMPLE_DAILY_CSV))
        fetcher = NikkeiVIFetcher(store)
        df = fetcher.get_daily_vi()
        assert df is not None
        assert df.shape[0] == 3
        assert list(df.columns) == ["Date", "Close", "Open", "High", "Low"]
        assert df["Close"].to_list() == [25.5, 26.0, 24.5]

    def test_parse_monthly_csv(self, mocker, store):
        mocker.patch("requests.get", return_value=mocker.Mock(status_code=200, content=self.SAMPLE_MONTHLY_CSV.encode("shift-jis"), text=self.SAMPLE_MONTHLY_CSV))
        fetcher = NikkeiVIFetcher(store)
        df = fetcher.get_monthly_vi()
        assert df is not None
        assert df.shape[0] == 3
        assert list(df.columns) == ["Date", "Close"]
        assert df["Close"].to_list() == [22.0, 21.5, 20.0]

    def test_vi_date_range(self, mocker, store):
        mocker.patch("requests.get", return_value=mocker.Mock(status_code=200, content=self.SAMPLE_DAILY_CSV.encode("shift-jis"), text=self.SAMPLE_DAILY_CSV))
        fetcher = NikkeiVIFetcher(store)
        df = fetcher.get_vi_for_period("2023-01-05", "2023-01-06")
        assert df is not None
        assert df.shape[0] == 2

    def test_vi_cache(self, mocker, store):
        mocker.patch("requests.get", return_value=mocker.Mock(status_code=200, content=self.SAMPLE_DAILY_CSV.encode("shift-jis"), text=self.SAMPLE_DAILY_CSV))
        fetcher = NikkeiVIFetcher(store)
        df1 = fetcher.get_daily_vi()
        spy = mocker.spy(fetcher, "_fetch_csv")
        df2 = fetcher.get_daily_vi()
        # 2回目は API 呼ばずにキャッシュから（spyが呼ばれない）
        assert spy.call_count == 0
        assert df2.shape[0] == df1.shape[0]

    def test_copyright_line_stripped(self, mocker, store):
        csv_with_copyright = self.SAMPLE_DAILY_CSV + "\n著作権: 日経平均株価指数\n"
        mocker.patch("requests.get", return_value=mocker.Mock(status_code=200, content=csv_with_copyright.encode("shift-jis"), text=csv_with_copyright))
        fetcher = NikkeiVIFetcher(store)
        df = fetcher.get_daily_vi()
        assert df.shape[0] == 3
