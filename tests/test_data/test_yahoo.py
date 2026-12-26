"""Phase 2: data/yahoo — 実yfinanceテスト（最小量）"""
from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

import polars as pl
import pytest
from pytest_mock import MockerFixture

from data.store import DataStore
from data.yahoo import YahooFetcher

if TYPE_CHECKING:
    import pandas as pd


@pytest.fixture
def store(tmp_path: str) -> DataStore:
    return DataStore(store_dir=str(tmp_path))


@pytest.fixture
def fetcher(store: DataStore) -> YahooFetcher:
    return YahooFetcher(store, {})


def _make_ohlcv(
    symbol: str,
    start: str,
    end: str,
    base_close: float = 1000.0,
) -> pl.DataFrame:
    """テスト用OHLCV DataFrame生成。"""
    dates = pl.date_range(
        datetime.date.fromisoformat(start),
        datetime.date.fromisoformat(end),
        interval="1d",
        eager=True,
    )
    n = len(dates)
    return pl.DataFrame({
        "Date": dates,
        "symbol": symbol,
        "Open": [float(base_close)] * n,
        "High": [float(base_close + 10)] * n,
        "Low": [float(base_close - 10)] * n,
        "Close": [float(base_close)] * n,
        "Volume": [float(1000000)] * n,
    })


class TestNeedsBackfill:
    def test_no_data(self, fetcher: YahooFetcher) -> None:
        """空parquet → backfill必要"""
        assert fetcher._needs_backfill("7203.T", datetime.date(2020, 1, 1)) is True

    def test_fully_covered(self, fetcher: YahooFetcher) -> None:
        """2020-01-05始まり + start=2020-01-01 + buffer=7日 → 不要"""
        df = _make_ohlcv("7203.T", "2020-01-05", "2024-12-31")
        fetcher.store.save("yahoo", df)
        assert fetcher._needs_backfill("7203.T", datetime.date(2020, 1, 1)) is False

    def test_gap_too_large(self, fetcher: YahooFetcher) -> None:
        """2024-01-03始まり + start=2020-01-01 → backfill必要"""
        df = _make_ohlcv("7203.T", "2024-01-03", "2024-12-31")
        fetcher.store.save("yahoo", df)
        assert fetcher._needs_backfill("7203.T", datetime.date(2020, 1, 1)) is True

    def test_different_symbol_independent(self, fetcher: YahooFetcher) -> None:
        """別銘柄のデータは影響しない"""
        df_a = _make_ohlcv("7203.T", "2024-01-03", "2024-12-31")
        fetcher.store.save("yahoo", df_a)
        # 6758.T はデータなし → backfill必要
        assert fetcher._needs_backfill("6758.T", datetime.date(2020, 1, 1)) is True


class TestGetOHLCVBackfill:
    def test_cache_hit_no_backfill(self, fetcher: YahooFetcher) -> None:
        """既存データがbuffer内 → cache返却のみ"""
        df = _make_ohlcv("7203.T", "2020-01-06", "2024-12-31")
        fetcher.store.save("yahoo", df)
        result = fetcher.get_ohlcv("7203.T", "2020-01-01", "2024-12-31")
        assert not result.is_empty()
        assert result["Date"].min() == datetime.date(2020, 1, 6)

    def test_cache_miss_no_data(self, fetcher: YahooFetcher, mocker: MockerFixture) -> None:
        """データなし → yfinance API呼び出し"""
        mock_hist = mocker.patch("data.yahoo.yf.Ticker")
        import pandas as pd
        idx = pd.DatetimeIndex(pd.date_range("2020-01-06", periods=5, freq="D"), name="Date")
        mock_df = pd.DataFrame({
            "Open": [1000] * 5, "High": [1010] * 5,
            "Low": [990] * 5, "Close": [1005] * 5, "Volume": [1e6] * 5,
        }, index=idx)
        mock_hist.return_value.history.return_value = mock_df

        result = fetcher.get_ohlcv("7203.T", "2020-01-01", "2024-12-31")
        assert not result.is_empty()
        assert mock_hist.return_value.history.call_count == 1
        # start/endが正しく渡されている
        call_args = mock_hist.return_value.history.call_args
        assert call_args[1]["start"] == "2020-01-01"

    def test_backfill_merge(self, fetcher: YahooFetcher, mocker: MockerFixture) -> None:
        """既存2024データ + backfillで2020-2023追加 → 統合"""
        # 既存: 2024-01-03〜
        existing = _make_ohlcv("7203.T", "2024-01-03", "2024-06-30")
        fetcher.store.save("yahoo", existing)

        # mock: backfill 2020〜2024-01-02
        mock_hist = mocker.patch("data.yahoo.yf.Ticker")
        import pandas as pd
        idx = pd.DatetimeIndex(pd.date_range("2020-01-06", periods=1000, freq="D"), name="Date")
        mock_df = pd.DataFrame({
            "Open": [1000.0] * 1000, "High": [1010.0] * 1000,
            "Low": [990.0] * 1000, "Close": [1005.0] * 1000, "Volume": [1e6] * 1000,
        }, index=idx)
        mock_hist.return_value.history.return_value = mock_df

        result = fetcher.get_ohlcv("7203.T", "2020-01-01", "2024-06-30")
        assert not result.is_empty()
        # backfill + 既存 = 1000 + existing
        assert len(result) > 1000
        assert result["Date"].min() <= datetime.date(2020, 1, 10)

    def test_backfill_skipped_when_covered(self, fetcher: YahooFetcher, mocker: MockerFixture) -> None:
        """buffer内データ → API呼び出しゼロ"""
        df = _make_ohlcv("7203.T", "2020-01-06", "2024-12-31")
        fetcher.store.save("yahoo", df)

        mock_hist = mocker.patch("data.yahoo.yf.Ticker")
        result = fetcher.get_ohlcv("7203.T", "2020-01-01", "2024-12-31")

        assert not result.is_empty()
        # APIは呼ばれない（cache hit）
        mock_hist.assert_not_called()


class TestTailUpdate:
    def test_tail_fetch_adds_new_dates(
        self, fetcher: YahooFetcher, mocker: MockerFixture,
    ) -> None:
        """既存2020〜12/30 + end=12/31 → 末尾差分のみAPI取得して追加"""
        existing = _make_ohlcv("7203.T", "2020-01-06", "2024-12-30")
        fetcher.store.save("yahoo", existing)

        import pandas as pd
        idx = pd.DatetimeIndex(pd.date_range("2024-12-25", periods=7, freq="D"), name="Date")
        mock_df = pd.DataFrame({
            "Open": [1000.0] * 7, "High": [1010.0] * 7,
            "Low": [990.0] * 7, "Close": [1005.0] * 7, "Volume": [1e6] * 7,
        }, index=idx)
        mock_ticker = mocker.patch("data.yahoo.yf.Ticker")
        mock_ticker.return_value.history.return_value = mock_df

        result = fetcher.get_ohlcv("7203.T", "2020-01-01", "2024-12-31")
        assert result["Date"].max() == datetime.date(2024, 12, 31)
        call_args = mock_ticker.return_value.history.call_args
        # 全期間ではなく末尾差分のみ取得
        assert call_args[1]["start"] > "2024-12-01"
        assert call_args[1]["end"] == "2024-12-31"


class TestUpdateUniverseOHLCV:
    @staticmethod
    def _mock_download_df(symbols: list[str], dates: list[str]) -> "pd.DataFrame":
        import pandas as pd

        idx = pd.DatetimeIndex(pd.date_range(dates[0], dates[-1], freq="D"), name="Date")
        cols = pd.MultiIndex.from_product(
            [symbols, ["Open", "High", "Low", "Close", "Volume"]],
            names=["Ticker", "Price"],
        )
        n = len(idx)
        data = [[1000.0] * n, [1010.0] * n, [990.0] * n, [1005.0] * n, [1e6] * n] * len(symbols)
        return pd.DataFrame(list(zip(*data)), index=idx, columns=cols)

    def test_tail_and_new_symbol_batch(
        self, fetcher: YahooFetcher, mocker: MockerFixture,
    ) -> None:
        """既存銘柄は末尾差分、新規銘柄は全期間を一括取得し1回で保存"""
        fetcher.store.save("yahoo", _make_ohlcv("AAA", "2020-01-06", "2024-12-30"))
        fetcher.store.save("yahoo", _make_ohlcv("CCC", "2020-01-06", "2024-12-31"))

        def fake_download(**kwargs: object) -> "pd.DataFrame":
            return self._mock_download_df(
                ["AAA", "BBB"], ["2024-12-25", "2024-12-31"],
            )

        mock_dl = mocker.patch("data.yahoo.yf.download", side_effect=fake_download)
        api_count, up_to_date, failed = fetcher.update_universe_ohlcv(
            ["AAA", "BBB", "CCC"], "2020-01-01", "2024-12-31",
        )
        assert api_count == 2
        assert up_to_date == 1
        assert failed == []
        assert mock_dl.call_count == 2  # full_history(BBB) + tail(AAA)

        saved = fetcher.store._read("yahoo")
        assert set(saved["symbol"].unique().to_list()) == {"AAA", "BBB", "CCC"}
        assert saved.filter(pl.col("symbol") == "AAA")["Date"].max() == datetime.date(2024, 12, 31)
        assert saved.filter(pl.col("symbol") == "BBB")["Date"].min() == datetime.date(2024, 12, 25)

    def test_batch_failure_falls_back_per_symbol(
        self, fetcher: YahooFetcher, mocker: MockerFixture,
    ) -> None:
        """バッチ全体が例外 → per-symbol Ticker.history でフォールバック"""
        mocker.patch("data.yahoo.yf.download", side_effect=Exception("network"))
        import pandas as pd
        idx = pd.DatetimeIndex(pd.date_range("2024-12-25", periods=7, freq="D"), name="Date")
        mock_df = pd.DataFrame({
            "Open": [1000.0] * 7, "High": [1010.0] * 7,
            "Low": [990.0] * 7, "Close": [1005.0] * 7, "Volume": [1e6] * 7,
        }, index=idx)
        mock_ticker = mocker.patch("data.yahoo.yf.Ticker")
        mock_ticker.return_value.history.return_value = mock_df

        api_count, up_to_date, failed = fetcher.update_universe_ohlcv(
            ["AAA"], "2020-01-01", "2024-12-31",
        )
        assert api_count == 1
        assert up_to_date == 0
        assert failed == []
        mock_ticker.assert_called_with("AAA")


class TestHistToPl:
    def test_int_columns_cast_to_float(self) -> None:
        """yfinanceがInt64を返してもFloat64に揃う（concat型不一致防止）"""
        import pandas as pd

        idx = pd.DatetimeIndex(pd.date_range("2024-12-25", periods=3, freq="D"), name="Date")
        pdf = pd.DataFrame({
            "Open": [1000, 1001, 1002],
            "High": [1010, 1011, 1012],
            "Low": [990, 991, 992],
            "Close": [1005, 1006, 1007],
            "Volume": [1000000, 1100000, 1200000],
        }, index=idx)
        out = YahooFetcher._hist_to_pl(pdf, "AAPL")
        for col in ("Open", "High", "Low", "Close", "Volume"):
            assert out.schema[col] == pl.Float64


class TestGetOHLCV:
    def test_fetch(self, fetcher: YahooFetcher) -> None:
        """実際に7203.Tを短期間取得"""
        df = fetcher.get_ohlcv("7203.T", "2024-01-04", "2024-01-10")
        if df.is_empty():
            pytest.skip("yfinanceからデータ取得失敗")
        assert df.columns == ["Date", "symbol", "Open", "High", "Low", "Close", "Volume"]
        assert df["symbol"].to_list()[0] == "7203.T"
        assert df.shape[0] >= 1

    def test_cache(self, fetcher: YahooFetcher) -> None:
        """2回目はキャッシュから"""
        df1 = fetcher.get_ohlcv("7203.T", "2024-01-04", "2024-01-10")
        if df1.is_empty():
            pytest.skip("yfinanceからデータ取得失敗")
        df2 = fetcher.get_ohlcv("7203.T", "2024-01-04", "2024-01-10")
        assert df2 is not None
        assert df2.shape[0] == df1.shape[0]


class TestGetOHLCVBatch:
    def test_fetch(self, fetcher: YahooFetcher) -> None:
        """複数銘柄一括取得"""
        df = fetcher.get_ohlcv_batch(["7203.T", "6758.T"], "2024-01-04", "2024-01-10")
        if df.is_empty():
            pytest.skip("yfinance batch取得失敗")
        symbols = df["symbol"].unique().to_list()
        assert "7203.T" in symbols
        assert "6758.T" in symbols


class TestGetIndex:
    def test_n225(self, fetcher: YahooFetcher) -> None:
        """日経平均実取得"""
        df = fetcher.get_index("^N225", "5d")
        if df.is_empty():
            pytest.skip("yfinance指数取得失敗")
        assert df["symbol"].to_list()[0] == "^N225"
        assert df.shape[0] >= 1


class TestGetStockList:
    def test_stub(self, fetcher: YahooFetcher) -> None:
        """スタブ→空DF"""
        result = fetcher.get_stock_list()
        assert result.is_empty()


class TestGetFundamentalsFromInfo:
    def test_parse_info(self, fetcher: YahooFetcher, mocker: MockerFixture) -> None:
        """Ticker.info から fundamentals 正常取得"""
        import pandas as pd

        mock_ticker = mocker.patch("data.yahoo.yf.Ticker")
        mock_ticker.return_value.info = {
            "sector": "Technology",
            "marketCap": 3000000000000,
        }
        # earnings_dates: 未来日なし → next_earnings_date = None
        mock_ticker.return_value.earnings_dates = pd.DataFrame({
            "EPS Estimate": [1.5],
        }, index=pd.DatetimeIndex(["2020-01-01"], name="Earnings Date"))

        result = fetcher.get_fundamentals_from_info("AAPL")
        assert result["sector"] == "Technology"
        assert result["market_cap"] == 3e12
        assert result["next_earnings_date"] is None
        assert result["fetched_at"] == datetime.date.today()

    def test_missing_fields(self, fetcher: YahooFetcher, mocker: MockerFixture) -> None:
        """info に sector/marketCap なし → fallback"""
        mock_ticker = mocker.patch("data.yahoo.yf.Ticker")
        mock_ticker.return_value.info = {}
        mock_ticker.return_value.earnings_dates = None

        result = fetcher.get_fundamentals_from_info("UNKNOWN")
        assert result["sector"] == "Unknown"
        assert result["market_cap"] is None

    def test_earnings_exception(self, fetcher: YahooFetcher, mocker: MockerFixture) -> None:
        """earnings_dates で例外発生 → None"""
        mock_ticker = mocker.patch("data.yahoo.yf.Ticker")
        mock_ticker.return_value.info = {"sector": "Tech", "marketCap": 1e9}
        from unittest.mock import PropertyMock
        pc = PropertyMock(side_effect=Exception("fail"))
        type(mock_ticker.return_value).earnings_dates = pc

        result = fetcher.get_fundamentals_from_info("AAPL")
        assert result["sector"] == "Tech"
        assert result["next_earnings_date"] is None


class TestGetFundamentalsBatchFromInfo:
    def test_batch_success(self, fetcher: YahooFetcher, mocker: MockerFixture) -> None:
        """複数銘柄正常取得"""
        mock_ticker = mocker.patch("data.yahoo.yf.Ticker")
        mock_ticker.return_value.info = {"sector": "Tech", "marketCap": 1e12}
        mock_ticker.return_value.earnings_dates = None

        result = fetcher.get_fundamentals_batch_from_info(["AAPL", "MSFT"])
        assert len(result) == 2
        assert set(result["symbol"].to_list()) == {"AAPL", "MSFT"}

    def test_batch_partial_failure(self, fetcher: YahooFetcher, mocker: MockerFixture) -> None:
        """一部銘柄失敗 → fallback row 付きで返却"""
        call_count = 0

        def mock_ticker_factory(symbol):
            nonlocal call_count
            call_count += 1
            mock = mocker.MagicMock()
            if call_count == 1:
                mock.info = {"sector": "Tech", "marketCap": 1e12}
                mock.earnings_dates = None
            else:
                mock.info = {}
                mock.earnings_dates = None
            return mock

        mocker.patch("data.yahoo.yf.Ticker", side_effect=mock_ticker_factory)
        result = fetcher.get_fundamentals_batch_from_info(["AAPL", "FAIL"])
        assert len(result) == 2
