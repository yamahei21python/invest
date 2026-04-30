"""Phase 5: portfolio/tracker.py テスト"""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock

import pytest

from core.models import Direction, ExitReason, ExitSignal, Position
from portfolio.tracker import PnLTracker


@pytest.fixture
def mock_db():
    db = MagicMock()
    db.close_position.return_value = 20000.0
    return db


@pytest.fixture
def tracker(mock_db):
    return PnLTracker(mock_db)


@pytest.fixture
def long_position():
    return Position(
        symbol="7203.T", entry_date=datetime.date(2024, 1, 15),
        entry_price=1000.0, quantity=100, direction=Direction.LONG,
        stop_loss=920.0, sector="電気機器", strategy_name="new_high",
    )


@pytest.fixture
def short_position():
    return Position(
        symbol="7203.T", entry_date=datetime.date(2024, 1, 15),
        entry_price=1000.0, quantity=100, direction=Direction.SHORT,
        stop_loss=1080.0, sector="電気機器", strategy_name="new_high",
    )


class TestPnLTracker:
    def test_record_trade_long_profit(self, tracker: PnLTracker, long_position: Position):
        exit_signal = ExitSignal(
            symbol="7203.T", date=datetime.date(2024, 2, 15),
            reason=ExitReason.TAKE_PROFIT, price=1200.0, quantity=100,
        )
        pnl = tracker.record_trade(long_position, exit_signal)
        assert pnl == 20000.0

    def test_record_trade_long_loss(self, tracker: PnLTracker, long_position: Position, mock_db):
        mock_db.close_position.return_value = -8000.0
        exit_signal = ExitSignal(
            symbol="7203.T", date=datetime.date(2024, 2, 15),
            reason=ExitReason.STOP_LOSS, price=920.0, quantity=100,
        )
        pnl = tracker.record_trade(long_position, exit_signal)
        assert pnl == -8000.0

    def test_record_trade_short_profit(self, tracker: PnLTracker, short_position: Position, mock_db):
        mock_db.close_position.return_value = 20000.0
        exit_signal = ExitSignal(
            symbol="7203.T", date=datetime.date(2024, 2, 15),
            reason=ExitReason.TAKE_PROFIT, price=800.0, quantity=100,
        )
        pnl = tracker.record_trade(short_position, exit_signal)
        assert pnl == 20000.0

    def test_record_trade_short_loss(self, tracker: PnLTracker, short_position: Position, mock_db):
        mock_db.close_position.return_value = -10000.0
        exit_signal = ExitSignal(
            symbol="7203.T", date=datetime.date(2024, 2, 15),
            reason=ExitReason.STOP_LOSS, price=1100.0, quantity=100,
        )
        pnl = tracker.record_trade(short_position, exit_signal)
        assert pnl == -10000.0

    def test_db_call_on_record(self, tracker: PnLTracker, long_position: Position):
        exit_signal = ExitSignal(
            symbol="7203.T", date=datetime.date(2024, 2, 15),
            reason=ExitReason.TAKE_PROFIT, price=1200.0, quantity=100,
        )
        tracker.record_trade(long_position, exit_signal)
        assert tracker.db.close_position.called

    def test_calc_total_pnl(self, tracker: PnLTracker, long_position: Position, mock_db):
        mock_db.close_position.side_effect = [20000.0, -5000.0]
        exit1 = ExitSignal("7203.T", datetime.date(2024, 2, 15), ExitReason.TAKE_PROFIT, 1200.0, 100)
        exit2 = ExitSignal("7203.T", datetime.date(2024, 3, 1), ExitReason.STOP_LOSS, 950.0, 100)

        pos2 = Position("9984.T", datetime.date(2024, 2, 1), 1000.0, 100, Direction.LONG, 920.0)
        tracker.record_trade(long_position, exit1)
        tracker.record_trade(pos2, exit2)
        total = tracker.calc_total_pnl()
        assert total == 15000.0

    def test_generate_weekly_report(self, tracker: PnLTracker):
        tracker.db.get_weekly_trades.return_value = [
            {"code": "7203.T", "side": "SELL", "date": "2024-02-15",
             "price": 1200.0, "quantity": 100, "pnl": 20000.0, "reason": "TP"},
            {"code": "9984.T", "side": "SELL", "date": "2024-02-16",
             "price": 920.0, "quantity": 100, "pnl": -8000.0, "reason": "SL"},
        ]
        report = tracker.generate_weekly_report()
        assert "7203.T" in report
        assert "20000" in report
        assert "9984.T" in report
        assert "-8000" in report
        assert "12,000" in report or "12000" in report  # total
