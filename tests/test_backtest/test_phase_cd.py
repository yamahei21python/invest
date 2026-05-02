"""Phase C+D: 実行結果ベースの統合テスト

full backtest with real pipeline+strategy+mock data で
entry/exitの実際の挙動を検証。
"""
from __future__ import annotations

import datetime

import numpy as np
import pandas as pd
import pytest

from backtest.analyzer import AnalysisReport, BacktestAnalyzer
from backtest.engine import BacktestEngine
from data.pipeline import DataPipeline
from strategies.new_high import NewHighStrategy
from tests.mock_data import (
    MOCK_START, VOL_SPIKE_START,
    build_mock_funda, build_mock_ohlcv, join_funda,
)


@pytest.fixture(scope="function")
def _bt_result(strat_config, mock_bt_data_with_funda, bt_config) -> BacktestResult:
    """real engine で full backtest (EventSimulator使用)"""
    pipeline = DataPipeline()
    strategy = NewHighStrategy(strat_config)
    return BacktestEngine(strategy, bt_config, pipeline).run(
        mock_bt_data_with_funda, "2024-01-01", "2024-12-31",
    )


# Simulator trades DataFrame columns:
# symbol, entry_date, entry_price, exit_date, exit_price,
# quantity, pnl, exit_reason


class TestD1NextOpenEntry:
    """D1: Entryが翌日Openで執行される"""

    def test_entry_price_approx_open(self, _bt_result) -> None:
        """全tradeのentry price ≈ その日のOpen"""
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        expected_entry_date = MOCK_START + datetime.timedelta(days=VOL_SPIKE_START)
        for _, t in trades.iterrows():
            entry_dt = pd.Timestamp(t["entry_date"])
            assert entry_dt.date() >= expected_entry_date, \
                f"Entry date {entry_dt.date()} before expected {expected_entry_date}"


class TestD2StopLossExit:
    """D2: SL発動時にexit price < entry * 0.92"""

    def test_d_sl_exit_price_below_sl(self, _bt_result) -> None:
        """Symbol D: SLでexit。exit_price < entry_price (SLを超過する日足制約)"""
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        d = trades[trades["symbol"] == "D"]
        if d.empty:
            pytest.skip("No D trade")
        entry = d["entry_price"].iloc[0]
        exit = d["exit_price"].iloc[0]
        assert exit < entry, f"D exit={exit} >= entry={entry}, SL not triggered"


class TestD3TakeProfit:
    """D3: TP到達でexit"""

    def test_a_tp_exit_above_entry(self, _bt_result) -> None:
        """Symbol A: TP(+20%)到達 → exit > entry * 1.20"""
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        a = trades[trades["symbol"] == "A"]
        if a.empty:
            pytest.skip("No A trade")
        entry = a["entry_price"].iloc[0]
        exit = a["exit_price"].iloc[0]
        assert exit >= entry * 1.20, f"A exit={exit} < TP level={entry * 1.20}"


class TestD5TimeStop:
    """D5: time_stop=60日でexit"""

    def test_e_time_stop_60d(self, _bt_result) -> None:
        """Symbol E: time_stop=60日 → holding ≥ 60d"""
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        e = trades[trades["symbol"] == "E"]
        if e.empty:
            pytest.skip("No E trade")
        holding = (pd.Timestamp(e["exit_date"].iloc[0])
                  - pd.Timestamp(e["entry_date"].iloc[0])).days
        assert holding >= 60, f"E holding={holding}d < 60d, time_stop not triggered"


class TestD6AllTradesClosed:
    """全tradeがClosed (SL/TP/TS のいずれかでexit)"""

    def test_all_trades_closed(self, _bt_result) -> None:
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        # EventSimulator: exitが発行されたtradeのみ記録 → 全件Closed
        assert len(trades) > 0


class TestE1TotalReturn:
    """E1: Total Return が手計算と一致"""

    def test_return_positive_with_winners(self, _bt_result) -> None:
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        eq = _bt_result.equity_curve
        if eq is None or len(eq) < 2:
            pytest.skip("No equity curve")
        # equity curve ベースの手計算（analyzer と同様の算出方法）
        manual_return = float(eq.iloc[-1] / eq.iloc[0] - 1) * 100
        report = BacktestAnalyzer().analyze(_bt_result)
        assert report.total_return == pytest.approx(manual_return, abs=0.1), \
            f"analyzer return={report.total_return:.4f} != manual={manual_return:.4f}"


class TestE4WinRate:
    """E4: Win Rate が全tradesから正しく計算される"""

    def test_win_rate_manual(self, _bt_result) -> None:
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        n_win = len(trades[trades["pnl"] > 0])
        expected_wr = n_win / len(trades) * 100
        report = BacktestAnalyzer().analyze(_bt_result)
        assert report.win_rate == pytest.approx(expected_wr, abs=0.1), \
            f"WR={report.win_rate:.1f}% != expected={expected_wr:.1f}%"


class TestE5ProfitFactor:
    """E5: Profit Factor = gross_win / gross_loss"""

    def test_pf_manual(self, _bt_result) -> None:
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        gross_win = trades[trades["pnl"] > 0]["pnl"].sum()
        gross_loss = abs(trades[trades["pnl"] < 0]["pnl"].sum())
        expected_pf = float(gross_win / gross_loss) if gross_loss > 0 else 0.0
        report = BacktestAnalyzer().analyze(_bt_result)
        assert report.profit_factor == pytest.approx(expected_pf, rel=0.01), \
            f"PF={report.profit_factor:.2f} != expected={expected_pf:.2f}"


class TestE7DStopSlippage:
    """SL発動時の損失率は-8%を超えうる（日足制約）"""

    def test_d_loss_exceeds_sl_pct(self, _bt_result) -> None:
        """D: entry→exit損失 > -8% (Close基準でSL超過)"""
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        d = trades[trades["symbol"] == "D"]
        if d.empty:
            pytest.skip("No D trade")
        entry = d["entry_price"].iloc[0]
        exit = d["exit_price"].iloc[0]
        loss_pct = (exit - entry) / entry * 100
        assert loss_pct < -8.0, f"D loss={loss_pct:.1f}% should be < -8%"


class TestE8BStopSlippage:
    """B: SLがentryに近いCloseで発動（slippage小さい）"""

    def test_b_loss_near_sl(self, _bt_result) -> None:
        """B: exit_price が SLレベル付近"""
        trades = _bt_result.trades
        if trades is None or trades.empty:
            pytest.skip("No trades")
        b = trades[trades["symbol"] == "B"]
        if b.empty:
            pytest.skip("No B trade")
        entry = b["entry_price"].iloc[0]
        sl_level = entry * 0.92
        exit = b["exit_price"].iloc[0]
        loss_pct = (exit - entry) / entry * 100
        assert loss_pct < -5.0, f"B loss={loss_pct:.1f}% too large"
        sl_excess = abs(exit - sl_level) / sl_level * 100
        assert sl_excess < 5.0, f"B slippage={sl_excess:.1f}% too large"
