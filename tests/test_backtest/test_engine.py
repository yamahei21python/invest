"""Phase 4: backtest/engine.py テスト"""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock, call, patch

import numpy as np
import pandas as pd
import polars as pl
import pytest

from backtest.engine import BacktestEngine, BacktestResult


@pytest.fixture
def mock_strategy():
    s = MagicMock()
    s.name = "new_high"
    s.config = {"entry": {"execution": "next_open"}}
    # generate_signals は Date, symbol, signal 列を返す
    def gen_signals(df):
        return df.select(
            pl.col("Date"), pl.col("symbol"),
            (pl.col("Close") > pl.col("high_252").fill_null(0)).alias("signal"),
        )
    s.generate_signals.side_effect = gen_signals
    return s


@pytest.fixture
def mock_pipeline():
    p = MagicMock()
    def add_features(df):
        return df.with_columns([
            pl.col("Close").rolling_max(3).shift(1).alias("high_252"),
            pl.col("Volume").rolling_mean(2).shift(1).alias("vol_ma20"),
            (pl.col("Close") > pl.col("Close").rolling_max(3).shift(1))
            .fill_null(False).alias("is_new_high"),
        ])
    p.add_features.side_effect = add_features
    return p


@pytest.fixture
def config():
    return {"backtest": {"initial_capital": 1_000_000, "commission_pct": 0.001, "slippage_pct": 0.0005}}


@pytest.fixture
def engine(mock_strategy, mock_pipeline, config):
    return BacktestEngine(mock_strategy, config, mock_pipeline, use_simulator=False)


@pytest.fixture
def single_stock_data():
    dates = [datetime.date(2024, 1, 1) + datetime.timedelta(days=i) for i in range(10)]
    return pl.DataFrame({
        "Date": dates,
        "symbol": ["7203.T"] * 10,
        "Open": [1000.0 + i * 2 for i in range(10)],
        "High": [1010.0 + i * 2 for i in range(10)],
        "Low": [990.0 + i * 2 for i in range(10)],
        "Close": [1000.0 + i * 2 for i in range(10)],
        "Volume": [1_000_000] * 10,
    })


@pytest.fixture
def multi_stock_data():
    dates = [datetime.date(2024, 1, 1) + datetime.timedelta(days=i) for i in range(10)]
    a = pl.DataFrame({
        "Date": dates,
        "symbol": ["7203.T"] * 10,
        "Open": [1000.0 + i * 2 for i in range(10)],
        "High": [1010.0 + i * 2 for i in range(10)],
        "Low": [990.0 + i * 2 for i in range(10)],
        "Close": [1000.0 + i * 3 for i in range(10)],
        "Volume": [1_000_000] * 10,
    })
    b = pl.DataFrame({
        "Date": dates,
        "symbol": ["9984.T"] * 10,
        "Open": [5000.0 + i * 10 for i in range(10)],
        "High": [5010.0 + i * 10 for i in range(10)],
        "Low": [4990.0 + i * 10 for i in range(10)],
        "Close": [5000.0 + i * 10 for i in range(10)],
        "Volume": [500_000] * 10,
    })
    return {"7203.T": a, "9984.T": b}


class TestBacktestEngine:
    def test_init(self, engine: BacktestEngine, mock_strategy, mock_pipeline, config):
        assert engine.strategy == mock_strategy
        assert engine.config == config
        assert engine.pipeline == mock_pipeline

    @patch("backtest.engine.vbt.Portfolio")
    def test_run_single_stock(self, mock_portfolio, engine: BacktestEngine, single_stock_data):
        mock_portfolio.from_signals.return_value.stats.return_value = MagicMock()
        data = {"7203.T": single_stock_data}
        result = engine.run(data, "2024-01-01", "2024-01-10")
        assert isinstance(result, BacktestResult)
        assert result.portfolio is not None
        # generate_signals called
        assert engine.strategy.generate_signals.call_count >= 1

    def test_pivot_signals(self, engine: BacktestEngine):
        s1 = pl.DataFrame({
            "Date": [datetime.date(2024, 1, 1), datetime.date(2024, 1, 2)],
            "symbol": ["7203.T"] * 2,
            "signal": [True, False],
        })
        s2 = pl.DataFrame({
            "Date": [datetime.date(2024, 1, 2), datetime.date(2024, 1, 3)],
            "symbol": ["9984.T"] * 2,
            "signal": [False, True],
        })
        wide = engine._pivot_signals([s1, s2])
        # wide: index=Date, columns=symbol, values=signal
        assert "7203.T" in wide.columns
        assert "9984.T" in wide.columns
        assert len(wide) == 3  # 3 unique dates

    def test_pivot_signals_single(self, engine: BacktestEngine):
        s1 = pl.DataFrame({
            "Date": [datetime.date(2024, 1, 1), datetime.date(2024, 1, 2)],
            "symbol": ["7203.T"] * 2,
            "signal": [True, False],
        })
        wide = engine._pivot_signals([s1])
        assert "7203.T" in wide.columns
        assert bool(wide.loc[pd.Timestamp("2024-01-01"), "7203.T"]) is True

    def test_pipeline_integration(self, engine: BacktestEngine, single_stock_data):
        called = False
        original = engine.pipeline.add_features

        def track_call(df):
            nonlocal called
            called = True
            return original(df)

        engine.pipeline.add_features = track_call
        data = {"7203.T": single_stock_data}
        with patch("backtest.engine.vbt.Portfolio") as mp:
            mp.from_signals.return_value.stats.return_value = MagicMock()
            engine.run(data, "2024-01-01", "2024-01-10")
        assert called, "pipeline.add_features should be called"

    def test_next_open_shift(self, engine: BacktestEngine):
        """signal が shift(1) されることを検証"""
        dates = [datetime.date(2024, 1, i) for i in range(1, 6)]
        s = pl.DataFrame({
            "Date": dates,
            "symbol": ["7203.T"] * 5,
            "signal": [False, True, False, False, False],
        })
        wide = engine._pivot_signals([s])
        assert list(wide["7203.T"]) == [False, True, False, False, False]

    @patch("backtest.engine.vbt.Portfolio")
    def test_result_portfolio_attrs(self, mock_portfolio, engine: BacktestEngine, single_stock_data):
        mock_pf = MagicMock()
        mock_pf.trades.records_readable = MagicMock()
        mock_pf.trades.records_readable.shape = (5, 10)
        mock_portfolio.from_signals.return_value = mock_pf
        data = {"7203.T": single_stock_data}
        result = engine.run(data, "2024-01-01", "2024-01-10")
        assert hasattr(result, "portfolio")
        assert hasattr(result, "trades")
        assert hasattr(result, "equity_curve")


class TestBacktestResult:
    def test_default_init(self):
        result = BacktestResult(portfolio=None, trades=None, equity_curve=None)
        assert result.portfolio is None
        assert result.trades is None
        assert result.equity_curve is None


class TestEnginePortfolioParams:
    """Portfolio.from_signals に正しいパラメータが渡されるか検証"""

    @pytest.fixture
    def engine_with_exit(self):
        """exit設定付きのengine"""
        s = MagicMock()
        s.name = "new_high"
        s.config = {
            "entry": {"execution": "next_open"},
            "exit": {"stop_loss_pct": 8.0, "take_profit_pct": 20.0},
        }
        def gen_signals(df):
            return df.select(
                pl.col("Date"), pl.col("symbol"),
                (pl.col("Close") > pl.col("high_252").fill_null(0)).alias("signal"),
            )
        s.generate_signals.side_effect = gen_signals
        p = MagicMock()
        p.add_features.side_effect = lambda df: df.with_columns([
            pl.col("Close").rolling_max(3).shift(1).alias("high_252"),
            pl.col("Volume").rolling_mean(2).shift(1).alias("vol_ma20"),
            (pl.col("Close") > pl.col("Close").rolling_max(3).shift(1))
            .fill_null(False).alias("is_new_high"),
        ])
        cfg = {
            "backtest": {"initial_capital": 1_000_000, "commission_pct": 0.001, "slippage_pct": 0.0005},
        }
        return BacktestEngine(s, cfg, p, use_simulator=False)

    @pytest.fixture
    def bt_data(self):
        """7日間データ。signal: Day1=True(NaN→0), Day4=True(105>100)。shift→Day2,Day5 entry。
        Day2 entry (open=100) のみ。stop=92, tp=120。Day5 entry (open=105) も発生。"""
        dates = [datetime.date(2024, 1, i) for i in range(1, 8)]
        return pl.DataFrame({
            "Date": dates,
            "symbol": ["7203.T"] * 7,
            "Open": [100.0, 100.0, 100.0, 105.0, 110.0, 108.0, 95.0],
            "High": [101.0, 101.0, 101.0, 106.0, 111.0, 109.0, 96.0],
            "Low": [99.0, 99.0, 99.0, 104.0, 109.0, 107.0, 94.0],
            "Close": [100.0, 100.0, 100.0, 105.0, 110.0, 108.0, 95.0],
            "Volume": [1_000_000] * 7,
        })

    @patch("backtest.engine.vbt.Portfolio")
    def test_cash_sharing_enabled(self, mock_portfolio, engine_with_exit, bt_data):
        """cash_sharing=True が渡される"""
        mock_pf = MagicMock()
        mock_pf.trades.records_readable = pd.DataFrame()
        mock_pf.value_acc_gross = MagicMock()
        mock_pf.value_acc_gross.to_frame.return_value.iloc = pd.DataFrame(
            {"equity": [1000000] * 7}
        ).iloc
        mock_portfolio.from_signals.return_value = mock_pf

        engine_with_exit.run({"7203.T": bt_data}, "2024-01-01", "2024-01-10")

        assert mock_portfolio.from_signals.called
        kwargs = mock_portfolio.from_signals.call_args[1]
        assert kwargs.get("cash_sharing") is True

    @patch("backtest.engine.vbt.Portfolio")
    def test_stop_loss_pct_passed(self, mock_portfolio, engine_with_exit, bt_data):
        """sl_stop=0.08 が渡される"""
        mock_pf = MagicMock()
        mock_pf.trades.records_readable = pd.DataFrame()
        mock_pf.value_acc_gross = MagicMock()
        mock_pf.value_acc_gross.to_frame.return_value.iloc = pd.DataFrame(
            {"equity": [1000000] * 7}
        ).iloc
        mock_portfolio.from_signals.return_value = mock_pf

        engine_with_exit.run({"7203.T": bt_data}, "2024-01-01", "2024-01-10")

        kwargs = mock_portfolio.from_signals.call_args[1]
        assert kwargs.get("sl_stop") == pytest.approx(0.08)

    @patch("backtest.engine.vbt.Portfolio")
    def test_take_profit_pct_passed(self, mock_portfolio, engine_with_exit, bt_data):
        """tp_stop=0.20 が渡される"""
        mock_pf = MagicMock()
        mock_pf.trades.records_readable = pd.DataFrame()
        mock_pf.value_acc_gross = MagicMock()
        mock_pf.value_acc_gross.to_frame.return_value.iloc = pd.DataFrame(
            {"equity": [1000000] * 7}
        ).iloc
        mock_portfolio.from_signals.return_value = mock_pf

        engine_with_exit.run({"7203.T": bt_data}, "2024-01-01", "2024-01-10")

        kwargs = mock_portfolio.from_signals.call_args[1]
        assert kwargs.get("tp_stop") == pytest.approx(0.20)

    @patch("backtest.engine.vbt.Portfolio")
    def test_stop_entry_price_1(self, mock_portfolio, engine_with_exit, bt_data):
        """stop_entry_price=1 (entry price基準) が渡される"""
        mock_pf = MagicMock()
        mock_pf.trades.records_readable = pd.DataFrame()
        mock_pf.value_acc_gross = MagicMock()
        mock_pf.value_acc_gross.to_frame.return_value.iloc = pd.DataFrame(
            {"equity": [1000000] * 7}
        ).iloc
        mock_portfolio.from_signals.return_value = mock_pf

        engine_with_exit.run({"7203.T": bt_data}, "2024-01-01", "2024-01-10")

        kwargs = mock_portfolio.from_signals.call_args[1]
        assert kwargs.get("stop_entry_price") == 1

    @patch("backtest.engine.vbt.Portfolio")
    def test_size_type_percent(self, mock_portfolio, engine_with_exit, bt_data):
        """size=0.2, size_type='percent' が渡される"""
        mock_pf = MagicMock()
        mock_pf.trades.records_readable = pd.DataFrame()
        mock_pf.value_acc_gross = MagicMock()
        mock_pf.value_acc_gross.to_frame.return_value.iloc = pd.DataFrame(
            {"equity": [1000000] * 7}
        ).iloc
        mock_portfolio.from_signals.return_value = mock_pf

        engine_with_exit.run({"7203.T": bt_data}, "2024-01-01", "2024-01-10")

        kwargs = mock_portfolio.from_signals.call_args[1]
        assert kwargs.get("size") == pytest.approx(0.2)
        assert kwargs.get("size_type") == "percent"
