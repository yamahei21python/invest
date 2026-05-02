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


# ---------------------------------------------------------------------------
# _analyze_from_trades (EventSimulator path)
# ---------------------------------------------------------------------------

class TestAnalyzeFromTrades:
    """BacktestAnalyzer._analyze_from_trades: portfolio=None の場合"""

    @pytest.fixture
    def analyzer(self) -> BacktestAnalyzer:
        return BacktestAnalyzer()

    @staticmethod
    def _eq(values: list[float], start: str = "2024-01-01") -> pd.Series:
        """DatetimeIndex付き equity_curve を生成"""
        idx = pd.date_range(start, periods=len(values), freq="D")
        return pd.Series(values, index=idx, name="equity")

    def test_empty_equity_curve(self, analyzer: BacktestAnalyzer) -> None:
        """equity_curve=None → 全ゼロ"""
        result = MagicMock()
        result.portfolio = None
        result.trades = None
        result.equity_curve = None
        report = analyzer.analyze(result)
        assert report.total_return == 0.0
        assert report.total_trades == 0

    def test_empty_trades(self, analyzer: BacktestAnalyzer) -> None:
        """trades空+equityあり → return/MDDのみ計算"""
        eq = self._eq([1_000_000, 1_100_000, 1_050_000])
        result = MagicMock()
        result.portfolio = None
        result.trades = pd.DataFrame()
        result.equity_curve = eq
        report = analyzer.analyze(result)
        assert report.total_return == pytest.approx(5.0)
        assert report.total_trades == 0
        assert report.win_rate == 0.0

    def test_single_winning_trade(self, analyzer: BacktestAnalyzer) -> None:
        """1勝0敗 → WR=100%, PF=0 (gross_loss=0 の安全設計)"""
        eq = self._eq([1_000_000, 1_100_000])
        trades_df = pd.DataFrame({
            "entry_date": [pd.Timestamp("2024-01-15")],
            "exit_date": [pd.Timestamp("2024-02-15")],
            "pnl": [50_000.0],
        })
        result = MagicMock()
        result.portfolio = None
        result.trades = trades_df
        result.equity_curve = eq
        report = analyzer.analyze(result)
        assert report.total_trades == 1
        assert report.win_rate == 100.0
        assert report.avg_win == 50_000.0
        assert report.avg_loss == 0.0
        assert report.profit_factor == 0.0  # gross_loss=0 → 0

    def test_mixed_trades(self, analyzer: BacktestAnalyzer) -> None:
        """3勝2敗 → 正しいWR/PF/payoff"""
        eq = self._eq([1_000_000, 1_050_000, 1_100_000, 1_080_000, 1_150_000])
        trades_df = pd.DataFrame({
            "entry_date": pd.to_datetime(["2024-01-15", "2024-01-20", "2024-02-01", "2024-02-10", "2024-03-01"]),
            "exit_date": pd.to_datetime(["2024-02-15", "2024-02-20", "2024-03-01", "2024-03-10", "2024-04-01"]),
            "pnl": [20_000.0, 10_000.0, 5_000.0, -8_000.0, -2_000.0],
        })
        result = MagicMock()
        result.portfolio = None
        result.trades = trades_df
        result.equity_curve = eq
        report = analyzer.analyze(result)
        assert report.total_trades == 5
        assert report.win_rate == 60.0  # 3/5
        assert report.profit_factor == pytest.approx(35_000.0 / 10_000.0)  # 3.5
        assert report.payoff_ratio == pytest.approx(
            (20_000 + 10_000 + 5_000) / 3 / 5_000,
        )

    def test_all_losing_trades(self, analyzer: BacktestAnalyzer) -> None:
        """全敗 → WR=0%, PF=0"""
        trades_df = pd.DataFrame({
            "entry_date": pd.to_datetime(["2024-01-15", "2024-02-01"]),
            "exit_date": pd.to_datetime(["2024-01-30", "2024-02-15"]),
            "pnl": [-5_000.0, -3_000.0],
        })
        eq = self._eq([1_000_000, 992_000])
        result = MagicMock()
        result.portfolio = None
        result.trades = trades_df
        result.equity_curve = eq
        report = analyzer.analyze(result)
        assert report.win_rate == 0.0
        assert report.profit_factor == 0.0
        assert report.avg_loss == 4_000.0  # (5000+3000)/2

    def test_avg_holding_days(self, analyzer: BacktestAnalyzer) -> None:
        """保有日数平均計算"""
        trades_df = pd.DataFrame({
            "entry_date": pd.to_datetime(["2024-01-15", "2024-02-01"]),
            "exit_date": pd.to_datetime(["2024-01-25", "2024-02-10"]),
            "pnl": [10_000.0, -5_000.0],
        })
        eq = self._eq([1_000_000, 1_005_000])
        result = MagicMock()
        result.portfolio = None
        result.trades = trades_df
        result.equity_curve = eq
        report = analyzer.analyze(result)
        assert report.avg_holding_days == 9.5  # (10 + 9) / 2

    def test_no_entry_exit_columns(self, analyzer: BacktestAnalyzer) -> None:
        """entry_date/exit_dateなし → avg_holding_days=0"""
        trades_df = pd.DataFrame({
            "pnl": [10_000.0, -5_000.0],
        })
        eq = self._eq([1_000_000, 1_005_000])
        result = MagicMock()
        result.portfolio = None
        result.trades = trades_df
        result.equity_curve = eq
        report = analyzer.analyze(result)
        assert report.avg_holding_days == 0.0
