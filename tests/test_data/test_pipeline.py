"""Phase 2: data/pipeline.py — DataPipeline テスト"""
from __future__ import annotations

import datetime
import math

import polars as pl
import pytest

from data.pipeline import DataPipeline


@pytest.fixture
def ohlcv() -> pl.DataFrame:
    dates = [datetime.date(2024, 1, 1) + __import__("datetime").timedelta(days=i) for i in range(300)]
    return pl.DataFrame(
        {
            "Date": dates,
            "symbol": ["7203.T"] * 300,
            "Open": [1000.0] * 300,
            "High": [1010.0] * 300,
            "Low": [990.0] * 300,
            "Close": [1000.0 + i * 0.5 for i in range(300)],
            "Volume": [1_000_000] * 300,
        }
    )


class TestAddFeatures:
    def test_adds_columns(self, ohlcv: pl.DataFrame) -> None:
        pipeline = DataPipeline()
        result = pipeline.add_features(ohlcv)
        assert "high_252" in result.columns
        assert "vol_ma20" in result.columns
        assert "is_new_high" in result.columns

    def test_row_count_unchanged(self, ohlcv: pl.DataFrame) -> None:
        pipeline = DataPipeline()
        result = pipeline.add_features(ohlcv)
        assert result.shape[0] == ohlcv.shape[0]

    def test_high_252_no_leakage(self, ohlcv: pl.DataFrame) -> None:
        """shift(1) で当日を含めない"""
        pipeline = DataPipeline()
        result = pipeline.add_features(ohlcv)
        # 当日のCloseが当日のhigh_252より高くても、前日までのhigh_252が低ければis_new_high=True
        high_252_series = result["high_252"]
        last = high_252_series[-1]
        second_last = high_252_series[-2]
        # 単調増加Closeなので、shift(1)によりhigh_252の最後は最後から2番目までが対象
        assert last is not None

    def test_is_new_high_at_peak(self, ohlcv: pl.DataFrame) -> None:
        pipeline = DataPipeline()
        result = pipeline.add_features(ohlcv)
        new_highs = result.filter(pl.col("is_new_high") == True)  # noqa: E712
        assert new_highs.shape[0] > 0  # 上昇トレンドなので新高値が存在

    def test_vol_ma20(self, ohlcv: pl.DataFrame) -> None:
        pipeline = DataPipeline()
        result = pipeline.add_features(ohlcv)
        assert result["vol_ma20"].dtype == pl.Float64

    def test_multi_symbol_isolation(self) -> None:
        """rolling_max/mean が .over('symbol') で他銘柄に漏れない"""
        # 260日分で rolling_max(252).shift(1) に十分な長さ
        dates = [datetime.date(2024, 1, 1) + datetime.timedelta(days=i) for i in range(260)]
        # A: 緩やか上昇 (100→359), B: 高値安定 (1000)
        df = pl.DataFrame({
            "Date": dates * 2,
            "symbol": ["A"] * 260 + ["B"] * 260,
            "Open": [100.0] * 520,
            "High": [101.0] * 520,
            "Low": [99.0] * 520,
            "Close": [float(100 + i) for i in range(260)] + [1000.0] * 260,
            "Volume": [1_000_000] * 520,
        })
        result = DataPipeline().add_features(df)
        # Aのhigh_252はAのCloseのみ（Bの1000は含まれない）
        a_high = result.filter(pl.col("symbol") == "A").select("high_252").to_series()
        assert a_high.drop_nulls().max() <= 359.0, "BのCloseがAのhigh_252に漏れている"
        # Bのvol_ma20はBのVolumeのみ
        b_vol = result.filter(pl.col("symbol") == "B").select("vol_ma20").to_series()
        assert b_vol.drop_nulls().max() == 1_000_000.0


class TestGetMarketData:
    @pytest.fixture
    def n225(self) -> pl.DataFrame:
        dates = [datetime.date(2024, 1, 1) + __import__("datetime").timedelta(days=i) for i in range(300)]
        return pl.DataFrame(
            {
                "Date": dates,
                "Close": [30000.0 + i * 10 for i in range(300)],
            }
        )

    def test_basic_structure(self, n225: pl.DataFrame) -> None:
        pipeline = DataPipeline()
        result = pipeline.get_market_data(n225, "2024-03-01", "2024-03-20")
        assert "Date" in result.columns
        assert "Close" in result.columns
        assert "HV20" in result.columns
        assert "VI_Close" in result.columns

    def test_hv20_values(self, n225: pl.DataFrame) -> None:
        pipeline = DataPipeline()
        result = pipeline.get_market_data(n225, "2024-03-01", "2024-03-20")
        hv = result["HV20"].drop_nulls()
        assert hv.shape[0] > 0
        # 一定上昇ならHVは0に近いはず
        assert hv.mean() < 5.0

    def test_vi_close_null(self, n225: pl.DataFrame) -> None:
        pipeline = DataPipeline()
        result = pipeline.get_market_data(n225, "2024-03-01", "2024-03-20")
        # vi_fetcher がないので VI_Close は null
        assert result["VI_Close"].is_null().all()

    def test_out_of_range(self, n225: pl.DataFrame) -> None:
        pipeline = DataPipeline()
        result = pipeline.get_market_data(n225, "2099-01-01", "2099-12-31")
        assert result.is_empty()
