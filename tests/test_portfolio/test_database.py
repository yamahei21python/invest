"""Phase 5: portfolio/database.py テスト"""
from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path

import pytest

from core.models import Direction, ExitReason, Position
from portfolio.database import PortfolioDB


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "test.db")
    return PortfolioDB(path)


class TestPortfolioDB:
    def test_open_and_close(self, db: PortfolioDB):
        pos = Position(
            symbol="7203.T", entry_date=datetime.date(2024, 1, 15),
            entry_price=1000.0, quantity=100, direction=Direction.LONG,
            stop_loss=920.0, sector="電気機器", strategy_name="new_high",
        )
        db.open_position(pos)
        opened = db.get_open_positions()
        assert len(opened) == 1
        assert opened[0].symbol == "7203.T"
        assert opened[0].quantity == 100

        pnl = db.close_position("7203.T", 1200.0, ExitReason.TAKE_PROFIT)
        assert pnl > 0
        assert len(db.get_open_positions()) == 0

    def test_open_initializes_trailing(self, db: PortfolioDB):
        pos = Position(
            symbol="7203.T", entry_date=datetime.date(2024, 1, 15),
            entry_price=1000.0, quantity=100, direction=Direction.LONG,
            stop_loss=920.0, sector="電気機器", strategy_name="new_high",
        )
        db.open_position(pos)
        rows = db.conn.execute("SELECT highest_price, lowest_price FROM positions WHERE code = '7203.T'").fetchone()
        assert rows[0] == 1000.0  # highest = entry_price
        assert rows[1] == 1000.0  # lowest = entry_price

    def test_partial_close(self, db: PortfolioDB):
        pos = Position(
            symbol="7203.T", entry_date=datetime.date(2024, 1, 15),
            entry_price=1000.0, quantity=100, direction=Direction.LONG,
            stop_loss=920.0, sector="電気機器", strategy_name="new_high",
        )
        db.open_position(pos)
        db.close_position("7203.T", 1200.0, ExitReason.TAKE_PROFIT, quantity=50)
        opened = db.get_open_positions()
        assert len(opened) == 1
        assert opened[0].quantity == 50

    def test_wal_mode(self, db: PortfolioDB):
        cursor = db.conn.execute("PRAGMA journal_mode")
        assert cursor.fetchone()[0] == "wal"

    def test_schema_version(self, db: PortfolioDB):
        cursor = db.conn.execute("PRAGMA user_version")
        ver = cursor.fetchone()[0]
        assert ver >= 1

    def test_get_weekly_trades(self, db: PortfolioDB):
        pos = Position(
            symbol="7203.T", entry_date=datetime.date(2024, 1, 15),
            entry_price=1000.0, quantity=100, direction=Direction.LONG,
            stop_loss=920.0, sector="電気機器", strategy_name="new_high",
        )
        db.open_position(pos)
        db.close_position("7203.T", 1200.0, ExitReason.TAKE_PROFIT)
        trades = db.get_weekly_trades()
        assert len(trades) > 0

    def test_record_daily_pnl(self, db: PortfolioDB):
        db.record_daily_pnl(datetime.date(2024, 1, 15), 1_100_000, 500_000, 600_000)
        rows = db.conn.execute("SELECT * FROM daily_pnl WHERE date = '2024-01-15'").fetchall()
        assert len(rows) == 1
        assert rows[0][1] == 1_100_000  # total_assets

    def test_update_position(self, db: PortfolioDB):
        pos = Position(
            symbol="7203.T", entry_date=datetime.date(2024, 1, 15),
            entry_price=1000.0, quantity=100, direction=Direction.LONG,
            stop_loss=920.0, sector="電気機器", strategy_name="new_high",
        )
        db.open_position(pos)
        db.update_position("7203.T", highest_price=1100.0, half_taken=True, quantity=50)
        opened = db.get_open_positions()
        assert opened[0].highest_price == 1100.0
        assert opened[0].half_taken is True
        assert opened[0].quantity == 50

    def test_idempotent_table_creation(self, db: PortfolioDB):
        """二重実行でエラーにならない"""
        db._create_tables()
        db._create_tables()  # should not raise

    def test_close_nonexistent(self, db: PortfolioDB):
        pnl = db.close_position("NONEXIST", 100.0, ExitReason.STOP_LOSS)
        assert pnl == 0.0

    def test_open_duplicate(self, db: PortfolioDB):
        pos = Position(
            symbol="7203.T", entry_date=datetime.date(2024, 1, 15),
            entry_price=1000.0, quantity=100, direction=Direction.LONG,
            stop_loss=920.0, sector="電気機器", strategy_name="new_high",
        )
        db.open_position(pos)
        pos2 = Position(
            symbol="7203.T", entry_date=datetime.date(2024, 2, 1),
            entry_price=1100.0, quantity=50, direction=Direction.LONG,
            stop_loss=1000.0, sector="電気機器", strategy_name="new_high",
        )
        db.open_position(pos2)
        opened = db.get_open_positions()
        assert len(opened) == 1  # REPLACE → 1件
