"""core/exit_rules — run_exit_rules chain優先度テストのみ。

単体ルールのテストは test_new_high.py の check_exits テストでカバー済。
ここではルールチェーンの優先度順序（SL > TP > TS > TIME）のみ検証。
"""
from __future__ import annotations

import datetime

import pytest

from core.config import ExitConfig
from core.exit_rules import (
    ExitRule,
    StopLossRule,
    TakeProfitRule,
    TimeStopRule,
    TrailingStopRule,
    run_exit_rules,
)
from core.models import Direction, ExitReason, Position


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def cfg() -> ExitConfig:
    return ExitConfig(
        stop_loss_pct=8.0,
        take_profit_pct=20.0,
        take_profit_action="half",
        trailing_stop_range=[5.0, 10.0],
        time_stop_days=60,
        time_stop_min_gain_pct=10.0,
        stop_limit_decline_pct=7.0,
    )


@pytest.fixture
def pos_long() -> Position:
    return Position(
        symbol="7203",
        entry_date=datetime.date(2024, 1, 15),
        entry_price=1000.0,
        quantity=100,
        direction=Direction.LONG,
        stop_loss=920.0,
        sector="製造",
        strategy_name="new_high",
    )


# ---------------------------------------------------------------------------
# run_exit_rules chain
# ---------------------------------------------------------------------------

class TestRunExitRules:
    """ルールチェーン: 優先度順（SL > TP > TS > TIME）で最初のマッチが返る"""

    def test_first_match_wins(self, cfg: ExitConfig, pos_long: Position) -> None:
        """SLが先にマッチ → SLが返る (TPも発動条件だがSL優先)"""
        rules: list[ExitRule] = [StopLossRule(cfg), TakeProfitRule(cfg)]
        ctx = {"open": 930.0, "high": 940.0, "low": 910.0, "close": 915.0,
               "date": datetime.date(2024, 1, 20)}
        sig = run_exit_rules(rules, pos_long, ctx)
        assert sig is not None
        assert sig.reason == ExitReason.STOP_LOSS

    def test_second_rule_matches_when_first_none(
        self, cfg: ExitConfig, pos_long: Position,
    ) -> None:
        """SL非発動 → TP判定へ"""
        rules: list[ExitRule] = [StopLossRule(cfg), TakeProfitRule(cfg)]
        ctx = {"open": 1290.0, "high": 1310.0, "low": 1285.0, "close": 1300.0,
               "date": datetime.date(2024, 1, 20)}
        sig = run_exit_rules(rules, pos_long, ctx)
        assert sig is not None
        assert sig.reason == ExitReason.TAKE_PROFIT

    def test_all_pass_none(self, cfg: ExitConfig, pos_long: Position) -> None:
        """全ルール非マッチ → None"""
        rules: list[ExitRule] = [
            StopLossRule(cfg), TakeProfitRule(cfg),
            TrailingStopRule(cfg), TimeStopRule(cfg),
        ]
        ctx = {"open": 1010.0, "high": 1020.0, "low": 1005.0, "close": 1015.0,
               "date": datetime.date(2024, 1, 25)}
        sig = run_exit_rules(rules, pos_long, ctx)
        assert sig is None

    def test_empty_rules(self, pos_long: Position) -> None:
        """ルール空リスト → None"""
        sig = run_exit_rules([], pos_long, {})
        assert sig is None
