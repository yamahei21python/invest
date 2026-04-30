"""Phase 1: core/models — データモデルテスト"""
from __future__ import annotations

import datetime

import pytest
from core.models import (
    Direction,
    ExitReason,
    ExitSignal,
    MarketCondition,
    Position,
    Signal,
    SignalType,
)


class TestDirection:
    def test_values(self) -> None:
        assert Direction.LONG.value == "LONG"
        assert Direction.SHORT.value == "SHORT"

    def test_inequality(self) -> None:
        assert Direction.LONG != Direction.SHORT


class TestSignalType:
    def test_values(self) -> None:
        assert SignalType.ENTRY.value == "ENTRY"
        assert SignalType.EXIT.value == "EXIT"


class TestExitReason:
    def test_all_reasons(self) -> None:
        assert ExitReason.STOP_LOSS.value == "SL"
        assert ExitReason.TAKE_PROFIT.value == "TP"
        assert ExitReason.TRAILING_STOP.value == "TS"
        assert ExitReason.TIME_STOP.value == "TIME"
        assert ExitReason.EARNINGS.value == "ER"

    def test_uniqueness(self) -> None:
        vals = [r.value for r in ExitReason]
        assert len(vals) == len(set(vals))


class TestMarketCondition:
    def test_values(self) -> None:
        assert MarketCondition.GREEN.value == "GREEN"
        assert MarketCondition.RED.value == "RED"

    def test_not_equal(self) -> None:
        assert MarketCondition.GREEN != MarketCondition.RED


class TestSignal:
    """Signal frozen dataclass テスト"""

    @pytest.fixture
    def sample(self) -> Signal:
        return Signal(
            symbol="7203.T",
            date=datetime.date(2024, 1, 15),
            direction=Direction.LONG,
            price=1500.0,
            stop_loss=1380.0,
        )

    def test_fields(self, sample: Signal) -> None:
        assert sample.symbol == "7203.T"
        assert sample.date == datetime.date(2024, 1, 15)
        assert sample.direction == Direction.LONG
        assert sample.price == 1500.0
        assert sample.stop_loss == 1380.0

    def test_frozen(self, sample: Signal) -> None:
        with pytest.raises(AttributeError):
            sample.price = 1600.0  # type: ignore[misc]

    def test_equality(self) -> None:
        a = Signal("7203.T", datetime.date(2024, 1, 15), Direction.LONG, 1500.0, 1380.0)
        b = Signal("7203.T", datetime.date(2024, 1, 15), Direction.LONG, 1500.0, 1380.0)
        assert a == b

    def test_short_signal(self) -> None:
        s = Signal("6758.T", datetime.date(2024, 6, 1), Direction.SHORT, 3000.0, 3300.0)
        assert s.direction == Direction.SHORT
        assert s.stop_loss > s.price  # ショートは逆


class TestExitSignal:
    """ExitSignal frozen dataclass テスト"""

    @pytest.fixture
    def sample(self) -> ExitSignal:
        return ExitSignal(
            symbol="7203.T",
            date=datetime.date(2024, 2, 15),
            reason=ExitReason.STOP_LOSS,
            price=920.0,
            quantity=100,
        )

    def test_fields(self, sample: ExitSignal) -> None:
        assert sample.symbol == "7203.T"
        assert sample.reason == ExitReason.STOP_LOSS
        assert sample.price == 920.0
        assert sample.quantity == 100

    def test_partial_exit(self) -> None:
        es = ExitSignal("7203.T", datetime.date(2024, 3, 1), ExitReason.TAKE_PROFIT, 1200.0, 50)
        assert es.quantity == 50

    def test_frozen(self, sample: ExitSignal) -> None:
        with pytest.raises(AttributeError):
            sample.quantity = 200  # type: ignore[misc]

    @pytest.mark.parametrize(
        ("reason", "expected"),
        [
            (ExitReason.STOP_LOSS, "SL"),
            (ExitReason.TAKE_PROFIT, "TP"),
            (ExitReason.TRAILING_STOP, "TS"),
            (ExitReason.TIME_STOP, "TIME"),
            (ExitReason.EARNINGS, "ER"),
        ],
    )
    def test_reason_label(self, reason: ExitReason, expected: str) -> None:
        es = ExitSignal("7203.T", datetime.date(2024, 1, 1), reason, 1000.0, 100)
        assert es.reason.value == expected


class TestPosition:
    """Position mutable dataclass テスト"""

    @pytest.fixture
    def pos_long(self) -> Position:
        return Position(
            symbol="7203.T",
            entry_date=datetime.date(2024, 1, 15),
            entry_price=1000.0,
            quantity=100,
            direction=Direction.LONG,
            stop_loss=920.0,
            sector="電気機器",
            strategy_name="new_high",
        )

    @pytest.fixture
    def pos_short(self) -> Position:
        return Position(
            symbol="6758.T",
            entry_date=datetime.date(2024, 6, 1),
            entry_price=3000.0,
            quantity=200,
            direction=Direction.SHORT,
            stop_loss=3300.0,
        )

    def test_long_fields(self, pos_long: Position) -> None:
        assert pos_long.symbol == "7203.T"
        assert pos_long.entry_price == 1000.0
        assert pos_long.quantity == 100
        assert pos_long.direction == Direction.LONG
        assert pos_long.sector == "電気機器"
        assert pos_long.strategy_name == "new_high"

    def test_short_fields(self, pos_short: Position) -> None:
        assert pos_short.direction == Direction.SHORT
        assert pos_short.sector == ""
        assert pos_short.strategy_name == ""

    def test_post_init_highest_lowest(self, pos_long: Position) -> None:
        """__post_init__ で entry_price が設定される"""
        assert pos_long.highest_price == 1000.0
        assert pos_long.lowest_price == 1000.0

    def test_post_init_defaults(self, pos_long: Position) -> None:
        assert pos_long.half_taken is False
        assert pos_long.stop_loss_hit is False
        assert pos_long.next_earnings_date is None

    def test_mutable_half_taken(self, pos_long: Position) -> None:
        pos_long.half_taken = True
        assert pos_long.half_taken is True

    def test_mutable_quantity(self, pos_long: Position) -> None:
        pos_long.quantity = 50
        assert pos_long.quantity == 50

    def test_mutable_stop_loss_hit(self, pos_long: Position) -> None:
        pos_long.stop_loss_hit = True
        assert pos_long.stop_loss_hit is True

    def test_mutable_highest_price(self, pos_long: Position) -> None:
        pos_long.highest_price = 1200.0
        assert pos_long.highest_price == 1200.0

    def test_next_earnings_date(self, pos_long: Position) -> None:
        ed = datetime.date(2024, 2, 10)
        pos_long.next_earnings_date = ed
        assert pos_long.next_earnings_date == ed

    def test_short_highest_lowest(self, pos_short: Position) -> None:
        assert pos_short.highest_price == 3000.0
        assert pos_short.lowest_price == 3000.0

    def test_minimal_construction(self) -> None:
        """必須フィールドのみで構築可能"""
        p = Position(
            symbol="1234.T",
            entry_date=datetime.date(2024, 1, 1),
            entry_price=500.0,
            quantity=10,
            direction=Direction.LONG,
            stop_loss=450.0,
        )
        assert p.symbol == "1234.T"
        assert p.sector == ""
        assert p.strategy_name == ""
        assert p.half_taken is False
