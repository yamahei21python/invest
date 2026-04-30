"""tests/test_data/test_lookahead_bias.py - ルックアヘッドバイアス検証"""
from __future__ import annotations
import pytest
import polars as pl
import datetime
from data.pipeline import DataPipeline

class TestLookaheadBias:
    @pytest.fixture
    def df_with_spike(self):
        """最終日だけ急騰するデータでルックアヘッドを検証"""
        dates = [datetime.date(2023, 1, 1) + datetime.timedelta(days=i) for i in range(260)]
        closes = [1000.0] * 259 + [1100.0]  # 最終日だけ急騰
        volumes = [1000000.0] * 259 + [3000000.0]
        return pl.DataFrame({
            "Date": dates, "symbol": ["7203.T"] * 260,
            "Open": closes, "High": [c+10 for c in closes], "Low": [c-10 for c in closes],
            "Close": closes, "Volume": volumes,
        })

    def test_high_252_excludes_today(self, df_with_spike):
        """当日終値(1100)がhigh_252に含まれない"""
        result = DataPipeline().add_features(df_with_spike)
        last_high = result["high_252"].last()
        assert last_high == 1000.0  # 259日目までの最高値=1000

    def test_vol_ma20_excludes_today(self, df_with_spike):
        """当日出来高(300万)がvol_ma20に含まれない"""
        result = DataPipeline().add_features(df_with_spike)
        last_vol_ma = result["vol_ma20"].last()
        assert last_vol_ma == 1000000.0  # 259日目までの平均

    def test_shift_preserves_length(self, df_with_spike):
        """shift(1)で行数が変わらない"""
        result = DataPipeline().add_features(df_with_spike)
        assert result.shape[0] == 260
