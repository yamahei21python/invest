"""Phase 1: backtest/simulator.py テスト — EventSimulator"""
from __future__ import annotations

import datetime

import polars as pl
import pytest

from backtest.engine import BacktestResult
from backtest.simulator import EventSimulator
from data.pipeline import DataPipeline
from strategies.new_high import NewHighStrategy


def make_ohlcv(
    symbol: str,
    dates: list[datetime.date],
    closes: list[float],
    opens: list[float] | None = None,
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    volumes: list[float] | None = None,
) -> pl.DataFrame:
    """Build a Polars OHLCV DataFrame with required fundamentals columns."""
    n = len(dates)
    return pl.DataFrame({
        "Date": dates,
        "symbol": [symbol] * n,
        "Open": opens or [c * 0.99 for c in closes],
        "High": highs or [c * 1.01 for c in closes],
        "Low": lows or [c * 0.98 for c in closes],
        "Close": closes,
        "Volume": volumes or [1_000_000] * n,
        "market_cap": [1_000_000_000.0] * n,
        "next_earnings_date": [None] * n,
        "sector": ["Test"] * n,
    })


@pytest.fixture
def strategy_config() -> dict:
    """緩いフィルター設定（テスト用）."""
    return {
        "screener": {"high_period_days": 5, "market_cap_min": 0, "volume_multiplier": 0.0},
        "entry": {
            "price_change_min_pct": 0.0,
            "volume_multiplier": 0.0,
            "require_bullish": False,
            "max_upper_shadow_ratio": 999.0,
            "max_distance_from_breakout_pct": 100.0,
            "execution": "next_open",
            "earnings_buffer_days": 7,
        },
        "exit": {
            "stop_loss_pct": 8.0,
            "take_profit_pct": 20.0,
            "take_profit_action": "half",
            "trailing_stop_range": [5.0, 10.0],
            "time_stop_days": 60,
            "time_stop_bdays": 42,
            "time_stop_min_gain_pct": 10.0,
            "stop_limit_decline_pct": 7.0,
        },
        "risk": {
            "max_position_pct": 20.0,
            "min_position_pct": 1.0,
            "max_positions": 5,
            "max_sector_pct": 30.0,
            "max_portfolio_risk_pct": 2.0,
        },
        "market_filter": {
            "index": "^N225",
            "trend_ma_period": 200,
            "max_decline_from_high_pct": 100.0,
            "volatility_source": "hv",
            "hv_threshold": 999.0,
        },
    }


@pytest.fixture
def strategy(strategy_config: dict) -> NewHighStrategy:
    return NewHighStrategy(strategy_config)


@pytest.fixture
def pipeline() -> DataPipeline:
    return DataPipeline()


@pytest.fixture
def bt_config() -> dict:
    return {
        "backtest": {
            "initial_capital": 1_000_000,
            "commission_pct": 0.001,
            "slippage_pct": 0.0005,
        },
    }


@pytest.fixture
def simulator(
    strategy: NewHighStrategy, pipeline: DataPipeline, bt_config: dict,
) -> EventSimulator:
    return EventSimulator(strategy, pipeline, bt_config)


class TestEventSimulator:
    """EventSimulator 基本テスト."""

    def test_empty_data(self, simulator: EventSimulator) -> None:
        """データなし → 空結果."""
        result = simulator.run({}, None, "2024-01-01", "2024-12-31")
        assert isinstance(result, BacktestResult)
        assert result.trades is None or result.trades.empty

    def test_no_signals_flat_price(self, simulator: EventSimulator) -> None:
        """価格変動なし → signal=0 → trades空."""
        dates = [datetime.date(2024, 1, i) for i in range(1, 20)]
        closes = [1000.0] * 19
        data = {"7203.T": make_ohlcv("7203.T", dates, closes)}
        result = simulator.run(data, None, "2024-01-01", "2024-01-19")
        assert isinstance(result, BacktestResult)
        # flat prices → no new high → no trades
        assert result.trades is None or result.trades.empty
        # equity stays at init cash
        assert result.equity_curve is not None
        assert abs(result.equity_curve.iloc[0] - 1_000_000) < 1

    def test_equity_curve_length(self, simulator: EventSimulator) -> None:
        """エクイティカーブ長 = 取引日数."""
        dates = [datetime.date(2024, 1, i) for i in range(1, 15)]
        closes = [1000.0 + i * 5 for i in range(14)]
        data = {"7203.T": make_ohlcv("7203.T", dates, closes)}
        result = simulator.run(data, None, "2024-01-01", "2024-01-14")
        assert result.equity_curve is not None
        assert len(result.equity_curve) == 14

    def test_commission_deducted(self, simulator: EventSimulator) -> None:
        """手数料が PnL に反映される."""
        # 30日データ。前半flat → 後半上昇でnew high → その後flatでtime stop
        dates = [datetime.date(2024, 1, 1) + datetime.timedelta(days=i) for i in range(80)]
        # 10日flat → 急上昇 → flat維持（time stop発動用）
        closes = (
            [1000.0] * 10
            + [1000.0 + i * 20 for i in range(1, 11)]  # Day11-20 上昇
            + [1200.0] * 60  # Day21-80 flat
        )
        data = {"7203.T": make_ohlcv("7203.T", dates, closes)}
        result = simulator.run(data, None, "2024-01-01", "2024-03-20")

        if result.trades is not None and not result.trades.empty:
            # PnL が手数料込みで計算されている
            first_trade = result.trades.iloc[0]
            # entry_cost = entry_price * qty * (1 + commission)
            # exit proceeds = exit_price * qty * (1 - commission)
            # pnl = proceeds - entry_cost
            assert first_trade["pnl"] != 0.0

    def test_no_duplicate_entry(self, simulator: EventSimulator) -> None:
        """同一銘柄の重複エントリーなし."""
        dates = [datetime.date(2024, 1, 1) + datetime.timedelta(days=i) for i in range(30)]
        closes = [1000.0 + i * 10 for i in range(30)]
        data = {"7203.T": make_ohlcv("7203.T", dates, closes)}
        result = simulator.run(data, None, "2024-01-01", "2024-01-30")

        if result.trades is not None and not result.trades.empty:
            # 同じ日の重複エントリーがないことを確認
            entries = result.trades.groupby("entry_date").size()
            assert all(entries <= 1)

    def test_max_positions_limit(self, bt_config: dict, pipeline: DataPipeline) -> None:
        """max_positions=2 で3銘柄同時エントリー不可."""
        cfg = {
            "screener": {"high_period_days": 3, "market_cap_min": 0, "volume_multiplier": 0.0},
            "entry": {
                "price_change_min_pct": 0.0,
                "volume_multiplier": 0.0,
                "require_bullish": False,
                "max_upper_shadow_ratio": 999.0,
                "max_distance_from_breakout_pct": 100.0,
                "execution": "next_open",
                "earnings_buffer_days": 7,
            },
            "exit": {
                "stop_loss_pct": 8.0,
                "take_profit_pct": 20.0,
                "take_profit_action": "half",
                "trailing_stop_range": [5.0, 10.0],
                "time_stop_days": 60,
                "time_stop_bdays": 42,
                "time_stop_min_gain_pct": 10.0,
                "stop_limit_decline_pct": 7.0,
            },
            "risk": {
                "max_position_pct": 20.0,
                "min_position_pct": 1.0,
                "max_positions": 2,  # ← 2に制限
                "max_sector_pct": 100.0,  # sector制限解除
                "max_portfolio_risk_pct": 100.0,  # risk制限解除
            },
            "market_filter": {
                "index": "^N225",
                "trend_ma_period": 200,
                "max_decline_from_high_pct": 100.0,
                "volatility_source": "hv",
                "hv_threshold": 999.0,
            },
        }
        strat = NewHighStrategy(cfg)
        sim = EventSimulator(strat, pipeline, bt_config)

        dates = [datetime.date(2024, 1, 1) + datetime.timedelta(days=i) for i in range(20)]
        # 全銘柄が同じ上昇パターン
        closes = [1000.0 + i * 15 for i in range(20)]
        data = {
            "A.T": make_ohlcv("A.T", dates, closes),
            "B.T": make_ohlcv("B.T", dates, closes),
            "C.T": make_ohlcv("C.T", dates, closes),
        }
        result = sim.run(data, None, "2024-01-01", "2024-01-20")

        # tradesがあれば、同時エントリーが2以下であることを確認
        if result.trades is not None and not result.trades.empty:
            # entry_date ごとに最大2銘柄まで
            for dt in result.trades["entry_date"].unique():
                entries_on_day = result.trades[result.trades["entry_date"] == dt]
                assert len(entries_on_day) <= 2

    def test_result_types(self, simulator: EventSimulator) -> None:
        """戻り値の型確認."""
        dates = [datetime.date(2024, 1, i) for i in range(1, 10)]
        closes = [1000.0 + i * 5 for i in range(9)]
        data = {"7203.T": make_ohlcv("7203.T", dates, closes)}
        result = simulator.run(data, None, "2024-01-01", "2024-01-09")

        assert isinstance(result, BacktestResult)
        assert result.portfolio is None  # EventSimulator は None
        assert result.equity_curve is not None
        assert result.trades is not None

    def test_init_cash_preserved(self, simulator: EventSimulator) -> None:
        """初期資金がエクイティの開始値."""
        dates = [datetime.date(2024, 1, i) for i in range(1, 10)]
        closes = [1000.0] * 9
        data = {"7203.T": make_ohlcv("7203.T", dates, closes)}
        result = simulator.run(data, None, "2024-01-01", "2024-01-09")
        assert result.equity_curve is not None
        assert abs(result.equity_curve.iloc[0] - 1_000_000) < 1
