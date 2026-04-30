"""Phase 1: core/registry — 戦略レジストリテスト"""
from __future__ import annotations

import polars as pl
import pytest

from core.interfaces import Strategy
from core.models import ExitSignal, MarketCondition, Position
from core.registry import get_strategy, list_strategies, register


# テスト用戦略
@register("test_dummy")
class _DummyStrategy(Strategy):
    def __init__(self, config: dict) -> None:
        self.config = config

    def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
        return df.select(["Date", "symbol"]).with_columns(pl.lit(False).alias("signal"))

    def check_exits(
        self, positions: list[Position], market_data: dict[str, pl.DataFrame],
    ) -> list[ExitSignal]:
        return []

    def should_trade(self, market_data: pl.DataFrame) -> MarketCondition:
        return MarketCondition.GREEN

    def calculate_size(self, capital: float, entry_price: float, stop_loss: float) -> int:
        return 0


class TestRegister:
    def test_registered_name(self) -> None:
        names = list_strategies()
        assert "test_dummy" in names

    def test_get_strategy(self) -> None:
        s = get_strategy("test_dummy", {})
        assert isinstance(s, Strategy)
        assert isinstance(s, _DummyStrategy)

    def test_get_strategy_with_config(self) -> None:
        s = get_strategy("test_dummy", {"key": "val"})
        assert s.config == {"key": "val"}

    def test_unknown_strategy(self) -> None:
        with pytest.raises(ValueError, match="Unknown strategy"):
            get_strategy("nonexistent", {})

    def test_list_strategies_sorted(self) -> None:
        names = list_strategies()
        assert names == sorted(names)

    def test_double_register(self) -> None:
        """同じ名前で上書き登録できる"""
        # 登録解除できないので上書きの挙動だけ確認

        @register("test_dummy")  # type: ignore[no-redef]
        class _OverrideStrategy(Strategy):
            def __init__(self, config: dict) -> None:
                self.config = config

            def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
                return df.select(["Date", "symbol"]).with_columns(pl.lit(True).alias("signal"))

            def check_exits(
                self, positions: list[Position], market_data: dict[str, pl.DataFrame],
            ) -> list[ExitSignal]:
                return []

            def should_trade(self, market_data: pl.DataFrame) -> MarketCondition:
                return MarketCondition.RED

            def calculate_size(self, capital: float, entry_price: float, stop_loss: float) -> int:
                return 100

        s = get_strategy("test_dummy", {})
        assert isinstance(s, _OverrideStrategy)
        # 上書きされているので should_trade が RED を返す
        assert s.should_trade(pl.DataFrame()) == MarketCondition.RED
