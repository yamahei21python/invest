"""portfolio/database.py update_position 境界ケース テスト。"""
from __future__ import annotations

import datetime

import pytest

from core.models import Direction, ExitReason, Position
from portfolio.database import PortfolioDB


@pytest.fixture
def db(tmp_path: str) -> PortfolioDB:
    path = str(tmp_path / "test.db")
    return PortfolioDB(path)


def _open_default(db: PortfolioDB, symbol: str = "7203.T") -> None:
    """デフォルトポジションをopen。"""
    pos = Position(
        symbol=symbol,
        entry_date=datetime.date(2024, 1, 15),
        entry_price=1000.0,
        quantity=100,
        direction=Direction.LONG,
        stop_loss=920.0,
        sector="電気機器",
        strategy_name="new_high",
    )
    db.open_position(pos)


class TestUpdatePosition:
    def test_next_earnings_date_none(self, db: PortfolioDB) -> None:
        """next_earnings_date=None → SQL NULL。"""
        _open_default(db)
        db.update_position("7203.T", next_earnings_date=None)
        opened = db.get_open_positions()
        assert opened[0].next_earnings_date is None

    def test_next_earnings_date_set(self, db: PortfolioDB) -> None:
        """next_earnings_date 設定 → ISO文字列で保存。"""
        _open_default(db)
        ed = datetime.date(2025, 6, 30)
        db.update_position("7203.T", next_earnings_date=ed)
        opened = db.get_open_positions()
        assert opened[0].next_earnings_date == ed

    def test_stop_loss_hit_toggle(self, db: PortfolioDB) -> None:
        """stop_loss_hit の True/False 切替。"""
        _open_default(db)
        # True に設定
        db.update_position("7203.T", stop_loss_hit=True)
        opened = db.get_open_positions()
        assert opened[0].stop_loss_hit is True
        # False に戻す
        db.update_position("7203.T", stop_loss_hit=False)
        opened = db.get_open_positions()
        assert opened[0].stop_loss_hit is False

    def test_multiple_fields_at_once(self, db: PortfolioDB) -> None:
        """複数フィールド同時更新。"""
        _open_default(db)
        ed = datetime.date(2025, 3, 15)
        db.update_position(
            "7203.T",
            highest_price=1200.0,
            lowest_price=950.0,
            half_taken=True,
            stop_loss_hit=False,
            next_earnings_date=ed,
            quantity=80,
        )
        opened = db.get_open_positions()
        assert opened[0].highest_price == 1200.0
        assert opened[0].lowest_price == 950.0
        assert opened[0].half_taken is True
        assert opened[0].stop_loss_hit is False
        assert opened[0].next_earnings_date == ed
        assert opened[0].quantity == 80

    def test_disallowed_field_ignored(self, db: PortfolioDB) -> None:
        """allowed 外のフィールドは無視される（例外なし）。"""
        _open_default(db)
        db.update_position("7203.T", fake_field="9999.T")  # type: ignore[arg-type]
        opened = db.get_open_positions()
        assert opened[0].symbol == "7203.T"

    def test_update_nonexistent_no_error(self, db: PortfolioDB) -> None:
        """存在しないポジションへの update はエラーにならない。"""
        db.update_position("NONEXIST", highest_price=9999.0)

    def test_stop_loss_update(self, db: PortfolioDB) -> None:
        """stop_loss の更新。"""
        _open_default(db)
        db.update_position("7203.T", stop_loss=950.0)
        opened = db.get_open_positions()
        assert opened[0].stop_loss == 950.0
