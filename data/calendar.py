"""data/calendar.py — 営業日カレンダー（exchange_calendars / XTKS）"""
from __future__ import annotations

import datetime

import exchange_calendars as xcals


class TradingCalendar:
    """東京証券取引所の営業日カレンダー。

    exchange_calendars ライブラリで XTKS カレンダーを提供。
    シングルトンパターンでインスタンスを共有。
    """

    _instance: TradingCalendar | None = None

    def __new__(cls) -> TradingCalendar:
        """シングルトン生成。"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._calendar = xcals.get_calendar("XTKS")
        return cls._instance

    def sessions_between(
        self, start: datetime.date, end: datetime.date,
    ) -> int:
        """2つの日付間の営業日数（start, end は含まない）。

        check_exits の time_stop 判定で使用:
          sessions_between(entry_date, today) >= time_stop_bdays

        Args:
            start: 開始日（エントリー日等）
            end: 終了日（当日等）

        Returns:
            営業日数
        """
        sessions = self._calendar.sessions_in_range(start, end)
        return max(0, len(sessions) - 1)

    def is_session(self, date: datetime.date) -> bool:
        """指定日が営業日か判定。

        Args:
            date: 判定対象日

        Returns:
            営業日なら True
        """
        return self._calendar.is_session(date)

    def next_session(self, date: datetime.date) -> datetime.date:
        """次の営業日を返す。

        Args:
            date: 基準日

        Returns:
            次の営業日
        """
        return self._calendar.next_session(date).date()

    def prev_session(self, date: datetime.date) -> datetime.date:
        """前の営業日を返す。

        Args:
            date: 基準日

        Returns:
            前の営業日
        """
        return self._calendar.previous_session(date).date()

    def sessions_in_range(
        self, start: datetime.date, end: datetime.date,
    ) -> list[datetime.date]:
        """指定期間の営業日一覧。

        Args:
            start: 開始日（含む）
            end: 終了日（含む）

        Returns:
            営業日のリスト
        """
        return [s.date() for s in self._calendar.sessions_in_range(start, end)]
