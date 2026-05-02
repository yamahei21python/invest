"""core/exit_rules — Chain of Responsibility パターンのエグジットルール群.

check_exits から分離した優先度順ルール:
1. 損切り (StopLossRule)
2. 利確・半分 (TakeProfitRule)
3. トレーリングストップ (TrailingStopRule)
4. 決算跨ぎ (EarningsRule)
5. タイムストップ (TimeStopRule)
"""
from __future__ import annotations

import datetime
from abc import ABC, abstractmethod
from dataclasses import dataclass

from core.config import ExitConfig
from core.models import ExitReason, ExitSignal, Position


@dataclass
class ExitContext:
    """エグジット判定用コンテキスト."""

    open: float
    high: float
    low: float
    close: float
    date: datetime.date
    prev_close: float | None = None
    earnings_buffer_days: int = 7


class ExitRule(ABC):
    """エグジットルールの抽象基底クラス.

    Attributes:
        cfg: エグジット設定。
    """

    def __init__(self, cfg: ExitConfig) -> None:
        self.cfg = cfg

    @abstractmethod
    def check(self, pos: Position, context: ExitContext | dict) -> ExitSignal | None:
        """ExitSignal があれば返す、なければ None。pos を mutate してよい。

        Args:
            pos: 保有ポジション。
            context: ExitContext または market_data dict。
                - open (float): 当日始値
                - high (float): 当日高値
                - low (float): 当日安値
                - close (float): 当日終値
                - date (datetime.date): 当日
                - prev_close (float | None): 前日終値
                - earnings_buffer_days (int): 決算バッファ日数

        Returns:
            ExitSignal or None。
        """


class StopLossRule(ExitRule):
    """優先度1: 損切り。ストップ安持ち越し対応含む。"""

    def check(self, pos: Position, context: ExitContext | dict) -> ExitSignal | None:
        """損切り判定。low が stop_loss 以下で発動。

        ストップ安スキップ: 始値が stop_loss を大きく下回る場合、
        stop_loss_hit=True にして翌日強制決済に持ち越す。

        Args:
            pos: 保有ポジション。
            context: ExitContext または market_data dict。

        Returns:
            STOP_LOSS ExitSignal or None。
        """
        low_price: float = context.low if hasattr(context, 'low') else context["low"]
        open_price: float = context.open if hasattr(context, 'open') else context["open"]
        close_price: float = context.close if hasattr(context, 'close') else context["close"]
        current_date: datetime.date = context.date if hasattr(context, 'date') else context["date"]

        if low_price <= pos.stop_loss and pos.stop_loss > 0:
            decline_pct = (open_price - pos.stop_loss) / pos.stop_loss * 100.0
            if decline_pct <= -self.cfg.stop_limit_decline_pct and not pos.stop_loss_hit:
                pos.stop_loss_hit = True
                return None
            if pos.stop_loss_hit:
                pos.stop_loss_hit = False
            return ExitSignal(
                symbol=pos.symbol,
                reason=ExitReason.STOP_LOSS,
                quantity=pos.quantity,
                date=current_date,
                price=close_price,
            )
        return None


class TakeProfitRule(ExitRule):
    """優先度2: 利確（半分ポジション決済）。"""

    def check(self, pos: Position, context: ExitContext | dict) -> ExitSignal | None:
        """利確判定。pnl_pct >= take_profit_pct で半分決済。

        Args:
            pos: 保有ポジション。
            context: ExitContext または market_data dict。

        Returns:
            TAKE_PROFIT ExitSignal or None。
        """
        if pos.half_taken:
            return None

        close_price: float = context.close if hasattr(context, 'close') else context["close"]
        current_date: datetime.date = context.date if hasattr(context, 'date') else context["date"]
        pnl_pct = (close_price - pos.entry_price) / pos.entry_price * 100.0

        if pnl_pct >= self.cfg.take_profit_pct and self.cfg.take_profit_action == "half":
            half = max(1, pos.quantity // 2)
            pos.half_taken = True
            pos.quantity = pos.quantity - half
            return ExitSignal(
                symbol=pos.symbol,
                reason=ExitReason.TAKE_PROFIT,
                quantity=half,
                date=current_date,
                price=close_price,
            )
        return None


class TrailingStopRule(ExitRule):
    """優先度3: トレーリングストップ（残り半分ポジション）。"""

    def check(self, pos: Position, context: ExitContext | dict) -> ExitSignal | None:
        """トレーリングストップ判定。half_taken=True の残りポジション対象。

        Args:
            pos: 保有ポジション。
            context: ExitContext または market_data dict。

        Returns:
            TRAILING_STOP ExitSignal or None。
        """
        if not pos.half_taken or pos.quantity <= 0:
            return None

        high_price: float = context.high if hasattr(context, 'high') else context["high"]
        close_price: float = context.close if hasattr(context, 'close') else context["close"]
        current_date: datetime.date = context.date if hasattr(context, 'date') else context["date"]

        high_since_entry: float = max(
            pos.highest_price or pos.entry_price, high_price,
        )
        if high_since_entry > (pos.highest_price or 0):
            pos.highest_price = high_since_entry

        trail_pct = (high_since_entry - close_price) / high_since_entry * 100.0
        gain_pct = (high_since_entry - pos.entry_price) / pos.entry_price * 100.0
        trail_threshold = self._trailing_threshold(gain_pct)

        if trail_pct >= trail_threshold:
            return ExitSignal(
                symbol=pos.symbol,
                reason=ExitReason.TRAILING_STOP,
                quantity=pos.quantity,
                date=current_date,
                price=close_price,
            )
        return None

    def _trailing_threshold(self, gain_pct: float) -> float:
        """利益に応じたトレーリング閾値。

        gain_pct 20%で tight(low), 40%以上で loose(high) に線形補間。

        Args:
            gain_pct: エントリーからの利益率（%）。

        Returns:
            トレーリング閾値（%）。
        """
        low, high = sorted(self.cfg.trailing_stop_range)
        if gain_pct <= 0:
            return high
        ratio = min(1.0, max(0.0, (gain_pct - 20.0) / 20.0))
        return low + (high - low) * ratio


class EarningsRule(ExitRule):
    """優先度4: 決算跨ぎ。保有中で決算前日かつ含み益不足→全決済。

    earnings_buffer_days は ExitConfig にないため、
    context["earnings_buffer_days"] で受け取る（呼び出し側責任）。
    """

    def check(self, pos: Position, context: ExitContext | dict) -> ExitSignal | None:
        """決算跨ぎ判定。決算前日かつ含み益<10%→全決済。

        Args:
            pos: 保有ポジション。
            context: ExitContext または market_data dict。
                - earnings_buffer_days (int): 決算バッファ日数。

        Returns:
            EARNINGS ExitSignal or None。
        """
        if not pos.next_earnings_date:
            return None

        close_price: float = context.close if hasattr(context, 'close') else context["close"]
        current_date: datetime.date = context.date if hasattr(context, 'date') else context["date"]
        buffer: int = context.earnings_buffer_days if hasattr(context, 'earnings_buffer_days') else context.get("earnings_buffer_days", 7)
        diff_days = (pos.next_earnings_date - current_date).days

        # 決算前日（diff_days == 1）のみ発動
        if diff_days == 1:
            pnl_pct = (close_price - pos.entry_price) / pos.entry_price * 100.0
            if pnl_pct < self.cfg.time_stop_min_gain_pct:
                return ExitSignal(
                    symbol=pos.symbol,
                    reason=ExitReason.EARNINGS,
                    quantity=pos.quantity,
                    date=current_date,
                    price=close_price,
                )
        return None


class TimeStopRule(ExitRule):
    """優先度5: タイムストップ。一定期間経過で含み益不足→全決済。"""

    def check(self, pos: Position, context: ExitContext | dict) -> ExitSignal | None:
        """タイムストップ判定。

        Args:
            pos: 保有ポジション。
            context: ExitContext または market_data dict。

        Returns:
            TIME_STOP ExitSignal or None。
        """
        close_price: float = context.close if hasattr(context, 'close') else context["close"]
        current_date: datetime.date = context.date if hasattr(context, 'date') else context["date"]
        days_held = (current_date - pos.entry_date).days

        if days_held >= self.cfg.time_stop_days:
            pnl_pct = (close_price - pos.entry_price) / pos.entry_price * 100.0
            if pnl_pct < self.cfg.time_stop_min_gain_pct:
                return ExitSignal(
                    symbol=pos.symbol,
                    reason=ExitReason.TIME_STOP,
                    quantity=pos.quantity,
                    date=current_date,
                    price=close_price,
                )
        return None


def run_exit_rules(
    rules: list[ExitRule],
    pos: Position,
    context: ExitContext | dict,
) -> ExitSignal | None:
    """ルールを順次評価。最初に ExitSignal を返したルールで打ち切り。

    Args:
        rules: ExitRule リスト（優先度順）。
        pos: 保有ポジション。
        context: ExitContext または market_data dict。

    Returns:
        最初にマッチした ExitSignal or None。
    """
    for rule in rules:
        signal = rule.check(pos, context)
        if signal is not None:
            return signal
    return None
