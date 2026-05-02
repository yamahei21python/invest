"""Phase B + A4: Signal生成ロジック検証"""
from __future__ import annotations

import datetime
from pathlib import Path

import polars as pl
import pytest
import yaml

from backtest.engine import BacktestEngine
from data.pipeline import DataPipeline
from strategies.new_high import NewHighStrategy
from tests.mock_data import MOCK_START, VOL_SPIKE_START, join_funda


@pytest.fixture(scope="function")
def _setup(strat_config, mock_bt_data, mock_funda):
    """real pipeline + real strategy で処理済みデータ"""
    pipeline = DataPipeline()
    strategy = NewHighStrategy(strat_config)
    data = join_funda(mock_bt_data, mock_funda)
    result = {}
    for sym, df in data.items():
        featured = pipeline.add_features(df)
        sig = strategy.generate_signals(featured)
        result[sym] = {"featured": featured, "signals": sig}
    return result


def _signal_dates(sig: pl.DataFrame) -> list[datetime.date]:
    """signal=Trueの日付リスト"""
    return sig.filter(pl.col("signal") == True).select("Date").to_series().to_list()


# ---------------------------------------------------------------------------
# B1: is_new_high判定
# ---------------------------------------------------------------------------
class TestB1IsNewHigh:
    """signal=True → is_new_high=True"""

    def test_a_signals_imply_new_high(self, _setup) -> None:
        featured = _setup["A"]["featured"]
        sig_dates = _signal_dates(_setup["A"]["signals"])
        assert len(sig_dates) > 0, "A should have signals"
        for d in sig_dates:
            row = featured.filter(pl.col("Date") == d).row(0, named=True)
            assert row["is_new_high"] is True, f"Day {d}: signal=True but is_new_high=False"

    def test_c_no_new_high_no_signals(self, _setup) -> None:
        nh_count = _setup["C"]["featured"].filter(pl.col("is_new_high") == True).shape[0]
        sig_count = len(_signal_dates(_setup["C"]["signals"]))
        assert nh_count == 0
        assert sig_count == 0


# ---------------------------------------------------------------------------
# B2: volume_multiplier=2.0
# ---------------------------------------------------------------------------
class TestB2VolumeFilter:
    def test_b_single_signal_on_spike_day(self, _setup) -> None:
        n = len(_signal_dates(_setup["B"]["signals"]))
        assert n == 1, f"B should have 1 signal, got {n}"

    def test_b_signal_day_volume_exceeds_threshold(self, _setup) -> None:
        featured = _setup["B"]["featured"]
        sig_dates = _signal_dates(_setup["B"]["signals"])
        assert len(sig_dates) == 1
        row = featured.filter(pl.col("Date") == sig_dates[0]).row(0, named=True)
        assert row["Volume"] > row["vol_ma20"] * 2.0

    def test_b_signal_date_is_spike_start(self, _setup) -> None:
        sig_dates = _signal_dates(_setup["B"]["signals"])
        expected = MOCK_START + datetime.timedelta(days=VOL_SPIKE_START)
        assert sig_dates[0] == expected


# ---------------------------------------------------------------------------
# B3: require_bullish (Close > Open)
# ---------------------------------------------------------------------------
class TestB3BullishCandle:
    def test_bearish_day_no_signal(self, strat_config, mock_bt_data, mock_funda) -> None:
        pipeline = DataPipeline()
        strategy = NewHighStrategy(strat_config)
        data = join_funda(mock_bt_data, mock_funda)
        df_a = data["A"].clone()

        # day252を陰線に: Open=Close+5 → Close < Open
        target_date = df_a.sort("Date").row(VOL_SPIKE_START, named=True)["Date"]
        target_close = df_a.filter(pl.col("Date") == target_date).select("Close").row(0)[0]
        df_a = df_a.with_columns(
            pl.when(pl.col("Date") == target_date)
            .then(pl.lit(target_close + 5.0))
            .otherwise(pl.col("Open"))
            .alias("Open")
        )

        featured = pipeline.add_features(df_a)
        sig = strategy.generate_signals(featured)
        row = sig.filter(pl.col("Date") == target_date)
        if not row.is_empty():
            assert row.select("signal").row(0)[0] is False, "陰線日はsignal=False"


# ---------------------------------------------------------------------------
# B4: max_distance_from_breakout=5%
# ---------------------------------------------------------------------------
class TestB4DistanceFilter:
    def test_a_all_signals_within_5pct(self, _setup) -> None:
        featured = _setup["A"]["featured"]
        sig_dates = _signal_dates(_setup["A"]["signals"])
        for d in sig_dates:
            row = featured.filter(pl.col("Date") == d).row(0, named=True)
            if row["high_252"] is not None and row["high_252"] > 0:
                dist = abs(row["Close"] - row["high_252"]) / row["high_252"] * 100
                assert dist <= 5.0, f"Day {d}: distance={dist:.2f}% > 5%"

    def test_b_signal_within_5pct(self, _setup) -> None:
        featured = _setup["B"]["featured"]
        sig_dates = _signal_dates(_setup["B"]["signals"])
        for d in sig_dates:
            row = featured.filter(pl.col("Date") == d).row(0, named=True)
            if row["high_252"] is not None and row["high_252"] > 0:
                dist = abs(row["Close"] - row["high_252"]) / row["high_252"] * 100
                assert dist <= 5.0


# ---------------------------------------------------------------------------
# B5: market_cap_min
# ---------------------------------------------------------------------------
class TestB5MarketCap:
    def test_a_market_cap_above_min(self, _setup) -> None:
        assert (_setup["A"]["featured"]["market_cap"] >= 1_000_000_000).all()


# ---------------------------------------------------------------------------
# B6: earnings_buffer_days=7
# ---------------------------------------------------------------------------
class TestB6EarningsBuffer:
    def test_e_max_2_signals(self, _setup) -> None:
        n = len(_signal_dates(_setup["E"]["signals"]))
        assert n <= 2, f"E should have ≤2 signals, got {n}"

    def test_e_signal_days_buffer_ok(self, _setup) -> None:
        featured = _setup["E"]["featured"]
        sig_dates = _signal_dates(_setup["E"]["signals"])
        for d in sig_dates:
            row = featured.filter(pl.col("Date") == d).row(0, named=True)
            if row["next_earnings_date"] is not None:
                diff = (row["next_earnings_date"] - d).days
                assert diff >= 7, f"Day {d}: earnings diff={diff} < 7"

    def test_e_blocked_days_exist(self, _setup) -> None:
        """is_new_high=True だが earnings buffer で弾かれた日が存在"""
        featured = _setup["E"]["featured"]
        sig_dates = _signal_dates(_setup["E"]["signals"])
        sig_set = set(sig_dates)
        # is_new_high=True かつ signal=False の日
        for row in featured.filter(pl.col("is_new_high") == True).iter_rows(named=True):
            d = row["Date"]
            if d in sig_set:
                continue
            if row["next_earnings_date"] is not None:
                diff = (row["next_earnings_date"] - d).days
                if 0 <= diff < 7:
                    return  # blocked day found
        pytest.fail("earnings bufferでblockされた日が見つからない")


# ---------------------------------------------------------------------------
# B7: Signal shift(1) → T+1執行
# ---------------------------------------------------------------------------
class TestB7SignalShift:
    def test_shift_moves_signal_forward(self, strat_config, mock_bt_data, mock_funda, bt_config) -> None:
        """shift(1)でsignal日が1日後にズレる"""
        pipeline = DataPipeline()
        strategy = NewHighStrategy(strat_config)
        data = join_funda(mock_bt_data, mock_funda)

        signals = []
        for sym, df in data.items():
            featured = pipeline.add_features(df)
            sig = strategy.generate_signals(featured)
            if not sig.is_empty() and "signal" in sig.columns:
                signals.append(sig)

        if not signals:
            return

        engine = BacktestEngine(strategy, bt_config, pipeline)
        wide = engine._pivot_signals(signals)
        shifted = wide.shift(1).fillna(False)

        # 最初のsignal日: shift前の最小Date → shift後はその1日後
        import pandas as pd
        before_dates = wide[wide.sum(axis=1) > 0].index
        after_dates = shifted[shifted.sum(axis=1) > 0].index
        if len(before_dates) > 0 and len(after_dates) > 0:
            assert after_dates[0] > before_dates[0], \
                f"shift後の最初のsignal日({after_dates[0]})がshift前({before_dates[0]})より前"


# ---------------------------------------------------------------------------
# B8: config全パラメータ
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def raw_new_high_config() -> dict:
    """new_high戦略YAML設定 (実ファイル読込). overrideなし."""
    return yaml.safe_load(Path("config/strategies/new_high.yaml").read_text())


class TestB8ConfigParams:
    def test_screener_params(self, strat_config) -> None:
        s = NewHighStrategy(strat_config)
        assert s.cfg.screener.high_period_days == 252
        assert s.cfg.screener.market_cap_min == 1_000_000_000
        assert s.cfg.screener.volume_avg_period == 20
        assert s.cfg.screener.volume_multiplier == 1.5

    def test_entry_params(self, raw_new_high_config) -> None:
        s = NewHighStrategy(raw_new_high_config)
        assert s.cfg.entry.price_change_min_pct == 3.0
        assert s.cfg.entry.volume_multiplier == 2.0
        assert s.cfg.entry.require_bullish is True
        assert s.cfg.entry.max_upper_shadow_ratio == 0.5
        assert s.cfg.entry.max_distance_from_breakout_pct == 5.0
        assert s.cfg.entry.earnings_buffer_days == 7

    def test_exit_params(self, strat_config) -> None:
        s = NewHighStrategy(strat_config)
        assert s.cfg.exit.stop_loss_pct == 8.0
        assert s.cfg.exit.take_profit_pct == 20.0
        assert s.cfg.exit.take_profit_action == "half"
        assert s.cfg.exit.trailing_stop_range == [5.0, 10.0]
        assert s.cfg.exit.time_stop_bdays == 42
        assert s.cfg.exit.time_stop_days == 60
        assert s.cfg.exit.time_stop_min_gain_pct == 10.0
        assert s.cfg.exit.stop_limit_decline_pct == 7.0

    def test_risk_params(self, strat_config) -> None:
        s = NewHighStrategy(strat_config)
        assert s.cfg.risk.max_position_pct == 20.0
        assert s.cfg.risk.min_position_pct == 10.0
        assert s.cfg.risk.max_positions == 5
        assert s.cfg.risk.max_sector_pct == 30.0
        assert s.cfg.risk.max_portfolio_risk_pct == 2.0

    def test_market_filter_params(self, strat_config) -> None:
        s = NewHighStrategy(strat_config)
        assert s.cfg.market_filter.index == "^N225"
        assert s.cfg.market_filter.trend_ma_period == 200
        assert s.cfg.market_filter.max_vix == 25.0
        assert s.cfg.market_filter.hv_threshold == 25.0


# ---------------------------------------------------------------------------
# A4: fundamentals join
# ---------------------------------------------------------------------------
class TestA4FundamentalsJoin:
    def test_all_symbols_have_funda_columns(self, mock_bt_data_with_funda) -> None:
        for sym, df in mock_bt_data_with_funda.items():
            assert "sector" in df.columns
            assert "market_cap" in df.columns
            assert "next_earnings_date" in df.columns

    def test_sector_values(self, mock_bt_data_with_funda) -> None:
        expected = {"A": "製造", "B": "金融", "C": "情報", "D": "素材", "E": "医薬"}
        for sym, df in mock_bt_data_with_funda.items():
            assert df["sector"].unique()[0] == expected[sym]

    def test_market_cap_value(self, mock_bt_data_with_funda) -> None:
        for sym, df in mock_bt_data_with_funda.items():
            assert df["market_cap"].unique()[0] == 1_000_000_000_000

    def test_e_earnings_date_set(self, mock_bt_data_with_funda) -> None:
        assert mock_bt_data_with_funda["A"]["next_earnings_date"].is_null().all()
        assert mock_bt_data_with_funda["E"]["next_earnings_date"].is_not_null().all()
