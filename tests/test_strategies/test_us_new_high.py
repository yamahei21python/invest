"""Phase 7.3: US新高値戦略テスト"""
from __future__ import annotations

import datetime

import polars as pl
import pytest

from core.registry import get_strategy, list_strategies
from strategies import load_all


@pytest.fixture(autouse=True)
def _load() -> None:
    load_all()


class TestUSNewHighRegistration:
    def test_registered(self) -> None:
        assert "us_new_high" in list_strategies()

    def test_instantiate(self) -> None:
        from cli.config import load_strategy_config

        name, cfg = load_strategy_config("us_new_high")
        strategy = get_strategy(name, cfg)
        assert strategy is not None


class TestUSNewHighGenerateSignals:
    def test_basic_signal(self) -> None:
        from cli.config import load_strategy_config

        name, cfg = load_strategy_config("us_new_high")
        strategy = get_strategy(name, cfg)

        df = pl.DataFrame(
            {
                "Date": [datetime.date(2025, 1, 2)] * 2,
                "symbol": ["AAPL", "MSFT"],
                "Open": [150.0, 400.0],
                "High": [155.0, 405.0],
                "Low": [149.0, 399.0],
                "Close": [152.0, 402.0],
                "Volume": [1100000.0, 800000.0],
                "high_252": [148.0, 398.0],
                "vol_ma20": [500000.0, 400000.0],
                "is_new_high": [True, False],
                "market_cap": [3e12, 2.5e12],
                "next_earnings_date": [datetime.date(2025, 4, 30), datetime.date(2025, 4, 28)],
                "sector": ["Technology", "Technology"],
            }
        )

        result = strategy.generate_signals(df)
        assert "signal" in result.columns
        assert len(result) == 2
        # AAPL: is_new_high=True, volume > vol_ma20*2.0, bullish → True
        # MSFT: is_new_high=False → False
        signals = result["signal"].to_list()
        assert signals[0] is True
        assert signals[1] is False


class TestUSNewHighShouldTrade:
    def test_green_market(self) -> None:
        from cli.config import load_strategy_config

        name, cfg = load_strategy_config("us_new_high")
        strategy = get_strategy(name, cfg)

        market_data = pl.DataFrame(
            {
                "Date": [datetime.date(2025, 1, 2)],
                "Close": [5000.0],
                "VI_Close": [15.0],
                "HV20": [12.0],
            }
        )
        assert strategy.should_trade(market_data).value == "GREEN"

    def test_red_high_vix(self) -> None:
        from cli.config import load_strategy_config

        name, cfg = load_strategy_config("us_new_high")
        strategy = get_strategy(name, cfg)

        market_data = pl.DataFrame(
            {
                "Date": [datetime.date(2025, 1, 2)],
                "Close": [5000.0],
                "VI_Close": [35.0],
                "HV20": [20.0],
            }
        )
        assert strategy.should_trade(market_data).value == "RED"


class TestUSConfigValues:
    def test_market_cap_min(self) -> None:
        """screener.market_cap_min == 10B。"""
        from cli.config import load_strategy_config

        name, cfg = load_strategy_config("us_new_high")
        assert cfg["screener"]["market_cap_min"] == 10_000_000_000

    def test_index(self) -> None:
        """market_filter.index == ^GSPC。"""
        from cli.config import load_strategy_config

        name, cfg = load_strategy_config("us_new_high")
        assert cfg["market_filter"]["index"] == "^GSPC"

    def test_max_vix(self) -> None:
        """market_filter.max_vix == 30.0。"""
        from cli.config import load_strategy_config

        name, cfg = load_strategy_config("us_new_high")
        assert cfg["market_filter"]["max_vix"] == 30.0

    def test_signal_rejects_small_cap(self) -> None:
        """market_cap < 10B → signal=False。"""
        from cli.config import load_strategy_config

        name, cfg = load_strategy_config("us_new_high")
        strategy = get_strategy(name, cfg)
        df = pl.DataFrame(
            {
                "Date": [datetime.date(2025, 1, 2)],
                "symbol": ["TINY"],
                "Open": [50.0],
                "High": [52.0],
                "Low": [49.0],
                "Close": [51.0],
                "Volume": [1000000.0],
                "high_252": [48.0],
                "vol_ma20": [300000.0],
                "is_new_high": [True],
                "market_cap": [5e9],  # 5B < 10B threshold
                "next_earnings_date": [None],
                "sector": ["Tech"],
            }
        )
        result = strategy.generate_signals(df)
        assert result["signal"][0] is False
