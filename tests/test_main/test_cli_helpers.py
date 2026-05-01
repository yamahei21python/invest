"""cli/helpers.py — market helper 関数テスト。"""
from __future__ import annotations

from cli.helpers import (
    _market_to_index_symbol,
    _market_to_symbol_suffix,
    _market_to_universe_path,
)


class TestMarketToUniversePath:
    def test_jp(self) -> None:
        assert _market_to_universe_path("jp") == "config/universe.csv"

    def test_us(self) -> None:
        assert _market_to_universe_path("us") == "config/universe_us.csv"


class TestMarketToSymbolSuffix:
    def test_jp(self) -> None:
        assert _market_to_symbol_suffix("jp") == ".T"

    def test_us(self) -> None:
        assert _market_to_symbol_suffix("us") == ""


class TestMarketToIndexSymbol:
    def test_jp(self) -> None:
        assert _market_to_index_symbol("jp") == "^N225"

    def test_us(self) -> None:
        assert _market_to_index_symbol("us") == "^GSPC"
