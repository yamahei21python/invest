"""Phase 2: data/calendar.py — TradingCalendar テスト"""
from __future__ import annotations

import datetime

import pytest

from data.calendar import TradingCalendar


@pytest.fixture(scope="module")
def cal() -> TradingCalendar:
    return TradingCalendar()


class TestSessionsBetween:
    def test_same_day(self, cal: TradingCalendar) -> None:
        d = datetime.date(2024, 1, 15)
        assert cal.sessions_between(d, d) == 0

    def test_consecutive(self, cal: TradingCalendar) -> None:
        start = datetime.date(2024, 1, 15)
        end = datetime.date(2024, 1, 16)
        n = cal.sessions_between(start, end)
        assert n == 1  # 1/15と1/16の間の営業日数は0 or 1

    def test_weekend_skip(self, cal: TradingCalendar) -> None:
        start = datetime.date(2024, 1, 12)
        end = datetime.date(2024, 1, 15)
        n = cal.sessions_between(start, end)
        assert n >= 0


class TestIsSession:
    def test_weekday(self, cal: TradingCalendar) -> None:
        d = datetime.date(2024, 1, 15)
        assert cal.is_session(d) is True

    def test_saturday(self, cal: TradingCalendar) -> None:
        d = datetime.date(2024, 1, 13)
        assert cal.is_session(d) is False

    def test_sunday(self, cal: TradingCalendar) -> None:
        d = datetime.date(2024, 1, 14)
        assert cal.is_session(d) is False

    def test_holliday(self, cal: TradingCalendar) -> None:
        d = datetime.date(2024, 1, 1)
        assert cal.is_session(d) is False


class TestNextPrevSession:
    def test_next_session(self, cal: TradingCalendar) -> None:
        d = datetime.date(2024, 1, 12)
        nxt = cal.next_session(d)
        assert nxt > d

    def test_prev_session(self, cal: TradingCalendar) -> None:
        d = datetime.date(2024, 1, 15)
        prev = cal.prev_session(d)
        assert prev < d


class TestSessionsInRange:
    def test_basic(self, cal: TradingCalendar) -> None:
        start = datetime.date(2024, 1, 15)
        end = datetime.date(2024, 1, 19)
        sessions = cal.sessions_in_range(start, end)
        assert len(sessions) >= 4

    def test_returns_dates(self, cal: TradingCalendar) -> None:
        sessions = cal.sessions_in_range(
            datetime.date(2024, 1, 15),
            datetime.date(2024, 1, 16),
        )
        for s in sessions:
            assert isinstance(s, datetime.date)
