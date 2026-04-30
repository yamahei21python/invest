"""Phase 5: portfolio/position.py テスト"""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock

import pytest

from core.models import Direction, Position
from portfolio.position import PositionManager


@pytest.fixture
def mock_db():
    db = MagicMock()
    db.get_open_positions.return_value = []
    return db


@pytest.fixture
def config():
    return {
        "risk": {"max_positions": 5, "max_sector_pct": 30.0, "min_position_pct": 10.0},
    }


@pytest.fixture
def manager(mock_db, config):
    return PositionManager(mock_db, config)


class TestPositionManager:
    def test_can_open_ok(self, manager: PositionManager):
        assert manager.can_open("電気機器", 1_000_000) is True

    def test_can_open_max_positions(self, manager: PositionManager, mock_db):
        positions = [
            Position(
                symbol=f"7203.T{i}", entry_date=datetime.date(2024, 1, 1),
                entry_price=1000.0, quantity=100, direction=Direction.LONG,
                stop_loss=920.0, sector="電気機器", strategy_name="test",
            )
            for i in range(5)
        ]
        mock_db.get_open_positions.return_value = positions
        assert manager.can_open("輸送用機器", 1_000_000) is False

    def test_can_open_sector_exposure(self, manager: PositionManager, mock_db):
        positions = [
            Position(
                symbol="7203.T", entry_date=datetime.date(2024, 1, 1),
                entry_price=1000.0, quantity=100, direction=Direction.LONG,
                stop_loss=920.0, sector="電気機器", strategy_name="test",
            )
            for _ in range(2)
        ]
        mock_db.get_open_positions.return_value = positions
        # 2 positions in same sector, each at 1000*100=100000, total=200000 vs capital=500000
        # sector_pct = 200000/500000 * 100 = 40% > 30% → can't open
        assert manager.can_open("電気機器", 500_000) is False

    def test_can_open_sector_ok(self, manager: PositionManager, mock_db):
        positions = [
            Position(
                symbol="7203.T", entry_date=datetime.date(2024, 1, 1),
                entry_price=1000.0, quantity=100, direction=Direction.LONG,
                stop_loss=920.0, sector="電気機器", strategy_name="test",
            )
        ]
        mock_db.get_open_positions.return_value = positions
        # 100000 / 1000000 = 10% < 30% → ok
        assert manager.can_open("電気機器", 1_000_000) is True

    def test_get_sector_exposure_empty(self, manager: PositionManager):
        exp = manager.get_sector_exposure()
        assert exp == {}

    def test_get_sector_exposure(self, manager: PositionManager, mock_db):
        positions = [
            Position(
                symbol="7203.T", entry_date=datetime.date(2024, 1, 1),
                entry_price=1000.0, quantity=100, direction=Direction.LONG,
                stop_loss=920.0, sector="電気機器", strategy_name="test",
            ),
            Position(
                symbol="9984.T", entry_date=datetime.date(2024, 1, 1),
                entry_price=5000.0, quantity=10, direction=Direction.LONG,
                stop_loss=4600.0, sector="情報・通信業", strategy_name="test",
            ),
        ]
        mock_db.get_open_positions.return_value = positions
        exp = manager.get_sector_exposure()
        assert "電気機器" in exp
        assert "情報・通信業" in exp
        assert exp["電気機器"] == 100000.0  # 1000*100
        assert exp["情報・通信業"] == 50000.0  # 5000*10
