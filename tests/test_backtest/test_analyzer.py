"""Phase 4: backtest/analyzer.py テスト"""
from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd
import pytest

from backtest.analyzer import AnalysisReport, BacktestAnalyzer


@pytest.fixture
def mock_result():
    """vbt.Portfolio のモック"""
    pf = MagicMock()
    # stats
    pf.stats.return_value = pd.Series({
        "Start": "2024-01-01",
        "End": "2024-06-30",
        "Total Return [%]": 25.0,
        "Max Drawdown [%]": -12.0,
        "Sharpe Ratio": 1.8,
        "Win Rate [%]": 42.0,
        "Profit Factor": 2.5,
        "Expectancy": 0.05,
    })
    # trades
    trades_df = pd.DataFrame({
        "Size": [100, 100, 100, 100, 100],
        "Entry Price": [1000.0] * 5,
        "Exit Price": [1200.0, 1100.0, 1050.0, 1300.0, 900.0],
        "PnL": [20000.0, 10000.0, 5000.0, 30000.0, -10000.0],
        "Return": [0.2, 0.1, 0.05, 0.3, -0.1],
        "Entry Time": pd.to_datetime(["2024-01-15"] * 5),
        "Exit Time": pd.to_datetime(["2024-02-15"] * 3 + ["2024-03-01"] * 2),
        "Direction": ["Long"] * 5,
    })
    pf.trades.records_readable = trades_df

    pf.value_acc_gross = MagicMock()
    pf.value_acc_gross.name = "equity"
    pf.value_acc_gross.to_frame.return_value = pd.DataFrame({"equity": [1_000_000, 1_050_000, 1_100_000]})

    result = MagicMock()
    result.portfolio = pf
    result.trades = trades_df
    result.equity_curve = pf.value_acc_gross.to_frame()["equity"]
    return result


@pytest.fixture
def analyzer():
    return BacktestAnalyzer()


class TestBacktestAnalyzer:
    def test_analyze(self, analyzer: BacktestAnalyzer, mock_result):
        report = analyzer.analyze(mock_result)
        assert isinstance(report, AnalysisReport)
        assert report.total_return == 25.0
        assert report.max_drawdown == -12.0
        assert report.sharpe_ratio == 1.8
        # WR/PF は全tradesから手計算: 4win/5total=80%, PF=65000/10000=6.5
        assert report.win_rate == 80.0
        assert report.profit_factor == 6.5

    def test_analyze_all_fields(self, analyzer: BacktestAnalyzer, mock_result):
        report = analyzer.analyze(mock_result)
        assert report.total_trades == 5
        assert report.cagr is not None
        assert report.sortino_ratio is not None
        assert report.payoff_ratio is not None
        assert report.avg_holding_days is not None

    def test_analyze_empty_trades(self, analyzer: BacktestAnalyzer):
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Total Return [%]": 0.0,
            "Max Drawdown [%]": 0.0,
            "Sharpe Ratio": 0.0,
            "Win Rate [%]": 0.0,
            "Profit Factor": 0.0,
            "Expectancy": 0.0,
        })
        pf.trades.records_readable = pd.DataFrame()
        pf.value_acc_gross = MagicMock()
        pf.value_acc_gross.name = "equity"
        pf.value_acc_gross.to_frame.return_value = pd.DataFrame({"equity": []})

        result = MagicMock()
        result.portfolio = pf
        result.trades = pd.DataFrame()
        result.equity_curve = pd.Series([], dtype=float)

        report = analyzer.analyze(result)
        assert report.total_return == 0.0
        assert report.total_trades == 0

    def test_check_kpi_all_pass(self, analyzer: BacktestAnalyzer):
        report = AnalysisReport(
            total_return=25.0, cagr=15.0, max_drawdown=-12.0,
            sharpe_ratio=1.5, sortino_ratio=2.0, win_rate=42.0,
            profit_factor=2.5, payoff_ratio=3.0, total_trades=50,
            avg_holding_days=30.0, avg_win=20000.0, avg_loss=-5000.0,
        )
        targets = {"profit_factor": 2.0, "max_drawdown": -15.0, "win_rate": (40.0, 45.0), "payoff_ratio": 2.5}
        result = analyzer.check_kpi(report, targets)
        assert all(result.values()), f"All KPIs should pass: {result}"

    def test_check_kpi_some_fail(self, analyzer: BacktestAnalyzer):
        report = AnalysisReport(
            total_return=5.0, cagr=3.0, max_drawdown=-25.0,
            sharpe_ratio=0.5, sortino_ratio=0.8, win_rate=30.0,
            profit_factor=1.2, payoff_ratio=1.5, total_trades=20,
            avg_holding_days=45.0, avg_win=5000.0, avg_loss=-4000.0,
        )
        targets = {"profit_factor": 2.0, "max_drawdown": -15.0, "win_rate": (40.0, 45.0), "payoff_ratio": 2.5}
        result = analyzer.check_kpi(report, targets)
        assert not all(result.values())
        assert result["profit_factor"] is False
        assert result["max_drawdown"] is False

    def test_check_kpi_with_string_targets(self, analyzer: BacktestAnalyzer):
        report = AnalysisReport(
            total_return=25.0, cagr=15.0, max_drawdown=-10.0,
            sharpe_ratio=1.5, sortino_ratio=2.0, win_rate=45.0,
            profit_factor=3.0, payoff_ratio=2.8, total_trades=50,
            avg_holding_days=30.0, avg_win=20000.0, avg_loss=-5000.0,
        )
        targets = {"profit_factor": ">=2.0", "max_drawdown": "<=-15.0", "win_rate": "40-45", "payoff_ratio": ">=2.5"}
        result = analyzer.check_kpi(report, targets)
        assert result["profit_factor"] is True
        assert result["max_drawdown"] is False  # -10 > -15 → not passed
        assert result["win_rate"] is True
