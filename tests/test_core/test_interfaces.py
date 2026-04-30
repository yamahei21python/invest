"""Phase 1: core/interfaces — ABC抽象基底テスト"""
from __future__ import annotations

import polars as pl
import pytest

from core.interfaces import DataSource, Notifier, Strategy
from core.models import ExitSignal, MarketCondition, Position


class TestStrategy:
    """Strategy ABC: abstractmethod 必須テスト"""

    def test_cannot_instantiate(self) -> None:
        with pytest.raises(TypeError):
            Strategy()  # type: ignore[abstract]

    def test_abstract_methods(self) -> None:
        """4つのabstractmethodが存在"""
        import inspect
        import abc

        methods = [
            m for m in Strategy.__abstractmethods__
        ]
        assert "generate_signals" in methods
        assert "check_exits" in methods
        assert "should_trade" in methods
        assert "calculate_size" in methods

    def test_method_signatures(self) -> None:
        """abstractmethodのシグネチャ確認"""
        sig_gen = Strategy.generate_signals.__annotations__
        assert "df" in sig_gen
        assert sig_gen["df"] == pl.DataFrame

        sig_exit = Strategy.check_exits.__annotations__
        assert "positions" in sig_exit
        assert "market_data" in sig_exit

        sig_trade = Strategy.should_trade.__annotations__
        assert "market_data" in sig_trade
        assert sig_trade["return"] == MarketCondition

        sig_size = Strategy.calculate_size.__annotations__
        assert "capital" in sig_size
        assert sig_size["return"] == int


class TestConcreteStrategy:
    """具象サブクラスが正しく実装されることを確認"""

    def test_implements_all(self) -> None:
        class ConcreteStrategy(Strategy):
            """最小限の実装"""

            def __init__(self, config: dict | None = None) -> None:
                self.config = config or {}

            def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
                return df.select(["Date", "symbol"]).with_columns(pl.lit(False).alias("signal"))

            def check_exits(
                self, positions: list[Position], market_data: dict[str, pl.DataFrame],
            ) -> list[ExitSignal]:
                return []

            def should_trade(self, market_data: pl.DataFrame) -> MarketCondition:
                return MarketCondition.GREEN

            def calculate_size(
                self, capital: float, entry_price: float, stop_loss: float,
            ) -> int:
                return 0

        s = ConcreteStrategy()
        df = pl.DataFrame({"Date": [1], "symbol": ["x"]})
        assert s.generate_signals(df).columns == ["Date", "symbol", "signal"]
        assert s.check_exits([], {}) == []
        assert s.should_trade(pl.DataFrame()) == MarketCondition.GREEN
        assert s.calculate_size(0, 0, 0) == 0

    def test_missing_method_raises(self) -> None:
        """1つ欠くとインスタンス化不可"""
        class BadStrategy(Strategy):  # type: ignore[abstract]
            def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
                return df

        with pytest.raises(TypeError):
            BadStrategy()


class TestDataSource:
    def test_cannot_instantiate(self) -> None:
        with pytest.raises(TypeError):
            DataSource()  # type: ignore[abstract]

    def test_abstract_methods(self) -> None:
        methods = DataSource.__abstractmethods__
        assert "get_ohlcv" in methods
        assert "get_stock_list" in methods


class TestNotifier:
    def test_cannot_instantiate(self) -> None:
        with pytest.raises(TypeError):
            Notifier()  # type: ignore[abstract]

    def test_abstract_send(self) -> None:
        assert "send" in Notifier.__abstractmethods__
