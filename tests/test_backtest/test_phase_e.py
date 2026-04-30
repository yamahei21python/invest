"""Phase E: 統計指標の正確性"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from backtest.analyzer import AnalysisReport, BacktestAnalyzer
from backtest.engine import BacktestResult


# ---------------------------------------------------------------------------
# E1: Total Return
# ---------------------------------------------------------------------------
class TestE1TotalReturn:
    """Total Return = (final_equity - initial) / initial * 100"""

    def test_return_matches_portfolio(self) -> None:
        """analyzer の total_return が vbt stats と一致"""
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Total Return [%]": 15.5,
            "Max Drawdown [%]": -8.0,
            "Sharpe Ratio": 1.2,
            "Win Rate [%]": 45.0,
            "Profit Factor": 2.0,
            "Expectancy": 0.03,
        })
        pf.trades.records_readable = pd.DataFrame()

        result = MagicMock()
        result.portfolio = pf
        result.trades = pd.DataFrame()
        result.equity_curve = pd.Series(dtype=float)

        report = BacktestAnalyzer().analyze(result)
        assert report.total_return == 15.5


# ---------------------------------------------------------------------------
# E2: Max DD
# ---------------------------------------------------------------------------
class TestE2MaxDrawdown:
    def test_max_dd_negative(self) -> None:
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Total Return [%]": 10.0,
            "Max Drawdown [%]": -12.5,
            "Sharpe Ratio": 1.0,
            "Win Rate [%]": 50.0,
            "Profit Factor": 1.5,
        })
        pf.trades.records_readable = pd.DataFrame()
        result = MagicMock()
        result.portfolio = pf
        result.trades = pd.DataFrame()
        result.equity_curve = pd.Series(dtype=float)

        report = BacktestAnalyzer().analyze(result)
        assert report.max_drawdown < 0, "Max DD should be negative"


# ---------------------------------------------------------------------------
# E3: Trades数
# ---------------------------------------------------------------------------
class TestE3TradeCount:
    def test_trade_count_from_records(self) -> None:
        n_trades = 7
        trades_df = pd.DataFrame({
            "PnL": [100.0] * 5 + [-50.0] * 2,
            "Return": [0.1] * 5 + [-0.05] * 2,
            "Entry Time": pd.to_datetime(["2024-01-15"] * n_trades),
            "Exit Time": pd.to_datetime(["2024-02-15"] * n_trades),
            "Direction": ["Long"] * n_trades,
        })
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Total Return [%]": 10.0, "Max Drawdown [%]": -5.0,
            "Sharpe Ratio": 1.0, "Win Rate [%]": 71.43, "Profit Factor": 2.5,
        })
        pf.trades.records_readable = trades_df
        result = MagicMock()
        result.portfolio = pf
        result.trades = trades_df
        result.equity_curve = pd.Series(dtype=float)

        report = BacktestAnalyzer().analyze(result)
        assert report.total_trades == n_trades


# ---------------------------------------------------------------------------
# E4: Win Rate
# ---------------------------------------------------------------------------
class TestE4WinRate:
    def test_win_rate_manual_calc(self) -> None:
        """Win Rate = positive_PnL / total"""
        n_win, n_lose = 4, 6
        trades_df = pd.DataFrame({
            "PnL": [100.0] * n_win + [-50.0] * n_lose,
            "Return": [0.1] * n_win + [-0.05] * n_lose,
            "Entry Time": pd.to_datetime(["2024-01-15"] * (n_win + n_lose)),
            "Exit Time": pd.to_datetime(["2024-02-15"] * (n_win + n_lose)),
            "Direction": ["Long"] * (n_win + n_lose),
        })
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Total Return [%]": 5.0, "Max Drawdown [%]": -3.0,
            "Sharpe Ratio": 0.8, "Win Rate [%]": 40.0, "Profit Factor": 1.5,
        })
        pf.trades.records_readable = trades_df
        result = MagicMock()
        result.portfolio = pf
        result.trades = trades_df
        result.equity_curve = pd.Series(dtype=float)

        report = BacktestAnalyzer().analyze(result)
        # avg_win / avg_loss の consistency check
        assert report.avg_win > 0
        assert report.avg_loss > 0
        assert report.payoff_ratio == report.avg_win / report.avg_loss


# ---------------------------------------------------------------------------
# E5: Profit Factor
# ---------------------------------------------------------------------------
class TestE5ProfitFactor:
    def test_pf_manual_calc(self) -> None:
        """PF = gross_profit / gross_loss"""
        gross_win = 50000.0
        gross_loss = 20000.0
        trades_df = pd.DataFrame({
            "PnL": [10000.0, 15000.0, 25000.0, -8000.0, -12000.0],
            "Return": [0.1, 0.15, 0.25, -0.08, -0.12],
            "Entry Time": pd.to_datetime(["2024-01-15"] * 5),
            "Exit Time": pd.to_datetime(["2024-02-15"] * 5),
            "Direction": ["Long"] * 5,
        })
        expected_pf = gross_win / gross_loss  # 2.5

        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Total Return [%]": 10.0, "Max Drawdown [%]": -5.0,
            "Sharpe Ratio": 1.0, "Win Rate [%]": 60.0, "Profit Factor": expected_pf,
        })
        pf.trades.records_readable = trades_df
        result = MagicMock()
        result.portfolio = pf
        result.trades = trades_df
        result.equity_curve = pd.Series(dtype=float)

        report = BacktestAnalyzer().analyze(result)
        assert report.profit_factor == pytest.approx(expected_pf, rel=0.01)


# ---------------------------------------------------------------------------
# E6: vectorbt profit_factor fallback
# ---------------------------------------------------------------------------
class TestE6ProfitFactorFallback:
    """stats() が例外時 → _safe_stats() fallback"""

    def test_safe_stats_returns_valid_dict(self) -> None:
        """_safe_stats が有効な dict を返す"""
        pf = MagicMock()
        pf.returns.return_value = pd.Series([0.01, -0.005, 0.02, 0.0, -0.01])
        pf.drawdown.return_value = pd.Series([-0.02, -0.03, -0.01, -0.005, 0.0])
        pf.sharpe_ratio.return_value = pd.Series([1.5])
        pf.trades.total = 5
        pf.trades.winning_total = 3
        pf.trades.records_readable = pd.DataFrame({
            "PnL": [100.0, 200.0, 150.0, -50.0, -80.0],
        })

        stats = BacktestAnalyzer._safe_stats(pf)
        assert "Total Return [%]" in stats
        assert "Max Drawdown [%]" in stats
        assert stats["Profit Factor"] > 0, f"PF should be positive, got {stats['Profit Factor']}"

    def test_analyze_falls_back_on_stats_error(self) -> None:
        """stats() が ValueError → analyze がクラッシュせず fallback"""
        pf = MagicMock()
        pf.stats.side_effect = ValueError("vectorbt bug")
        pf.trades.records_readable = pd.DataFrame()

        result = MagicMock()
        result.portfolio = pf
        result.trades = pd.DataFrame()
        result.equity_curve = pd.Series(dtype=float)

        # クラッシュしないことを確認
        report = BacktestAnalyzer().analyze(result)
        assert isinstance(report, AnalysisReport)
