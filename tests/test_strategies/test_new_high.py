"""tests/test_strategies/test_new_high.py"""
from __future__ import annotations

import datetime

import polars as pl
import pytest

from core.models import Direction, ExitReason, MarketCondition, Position
from strategies.new_high import NewHighStrategy

TEST_CONFIG = {
    "screener": {
        "high_period_days": 252,
        "market_cap_min": 1000000000,
        "volume_avg_period": 20,
        "volume_multiplier": 1.5,
    },
    "entry": {
        "price_change_min_pct": 3.0,
        "volume_multiplier": 2.0,
        "require_bullish": True,
        "max_upper_shadow_ratio": 0.5,
        "max_distance_from_breakout_pct": 5.0,
        "execution": "next_open",
        "earnings_buffer_days": 7,
    },
    "exit": {
        "stop_loss_pct": 8.0,
        "take_profit_pct": 20.0,
        "take_profit_action": "half",
        "trailing_stop_range": [5.0, 10.0],
        "time_stop_days": 60,
        "time_stop_bdays": 42,
        "time_stop_min_gain_pct": 10.0,
        "stop_limit_decline_pct": 7.0,
    },
    "risk": {
        "max_position_pct": 20.0,
        "min_position_pct": 10.0,
        "max_positions": 5,
        "max_sector_pct": 30.0,
        "max_portfolio_risk_pct": 2.0,
    },
    "market_filter": {
        "index": "^N225",
        "trend_ma_period": 200,
        "max_decline_from_high_pct": 10.0,
        "volatility_source": "vi",
        "max_vix": 25.0,
        "hv_period": 20,
        "hv_threshold": 25.0,
    },
}


@pytest.fixture
def strategy() -> NewHighStrategy:
    return NewHighStrategy(TEST_CONFIG)


@pytest.fixture
def sample_ohlcv() -> pl.DataFrame:
    dates = [datetime.date(2023, 1, 1) + datetime.timedelta(days=i) for i in range(260)]
    close = [1000.0] * 260
    close[30] = 1035.0
    volume = [1000000.0] * 260
    volume[30] = 2500000.0
    df = pl.DataFrame(
        {
            "Date": dates,
            "symbol": ["7203.T"] * 260,
            "Open": [c - 10 if i != 30 else 1005.0 for i, c in enumerate(close)],
            "High": [c + 15 for c in close],
            "Low": [c - 15 for c in close],
            "Close": close,
            "Volume": volume,
            "high_252": [1000.0] * 260,
            "vol_ma20": [1000000.0] * 260,
            "is_new_high": [False] * 260,
            "next_earnings_date": [None] * 260,
            "sector": ["電気機器"] * 260,
            "market_cap": [500000000000] * 260,
        }
    )
    df = df.with_columns(
        pl.when(pl.int_range(0, pl.len()) == 30)
        .then(True)
        .otherwise(False)
        .alias("is_new_high")
    )
    return df


class TestGenerateSignals:
    def test_basic(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        result = strategy.generate_signals(sample_ohlcv)
        assert result["signal"].to_list()[30] is True

    def test_no_volume(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(
            pl.when(pl.int_range(0, pl.len()) == 30)
            .then(500000.0)
            .otherwise(pl.col("Volume"))
            .alias("Volume")
        )
        result = strategy.generate_signals(df)
        assert result["signal"].to_list()[30] is False

    def test_bearish(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(
            pl.when(pl.int_range(0, pl.len()) == 30)
            .then(pl.col("Close") - 40)
            .otherwise(pl.col("Close"))
            .alias("Close")
        )
        result = strategy.generate_signals(df)
        assert result["signal"].to_list()[30] is False

    def test_too_far(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(
            pl.when(pl.int_range(0, pl.len()) == 30)
            .then(1100.0)
            .otherwise(pl.col("Close"))
            .alias("Close")
        )
        result = strategy.generate_signals(df)
        assert result["signal"].to_list()[30] is False

    def test_no_new_high(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(pl.lit(False).alias("is_new_high"))
        result = strategy.generate_signals(df)
        assert result["signal"].to_list()[30] is False

    def test_high_252_null(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(
            pl.when(pl.int_range(0, pl.len()) == 5)
            .then(True)
            .otherwise(False)
            .alias("is_new_high"),
        )
        small = df.slice(0, 10).with_columns(
            pl.lit(None).alias("high_252"),
            pl.lit(None).alias("vol_ma20"),
        )
        result = strategy.generate_signals(small)
        assert result["signal"].to_list()[5] is False

    def test_earnings_soon(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(
            pl.when(pl.int_range(0, pl.len()) == 30)
            .then(datetime.date(2023, 2, 3))
            .otherwise(pl.col("next_earnings_date"))
            .alias("next_earnings_date")
        )
        result = strategy.generate_signals(df)
        assert result["signal"].to_list()[30] is False

    def test_earnings_null(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        result = strategy.generate_signals(sample_ohlcv)
        assert result["signal"].to_list()[30] is True

    def test_market_cap_filter(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(
            pl.when(pl.int_range(0, pl.len()) == 30)
            .then(500000000.0)
            .otherwise(pl.col("market_cap"))
            .alias("market_cap")
        )
        result = strategy.generate_signals(df)
        assert result["signal"].to_list()[30] is False

    def test_market_cap_null(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(pl.lit(None).alias("market_cap"))
        result = strategy.generate_signals(df)
        assert result["signal"].to_list()[30] is True

    def test_zero_volume_excluded(self, strategy: NewHighStrategy, sample_ohlcv: pl.DataFrame) -> None:
        df = sample_ohlcv.with_columns(
            pl.when(pl.int_range(0, pl.len()) == 30)
            .then(0.0)
            .otherwise(pl.col("Volume"))
            .alias("Volume")
        )
        result = strategy.generate_signals(df)
        assert result["signal"].to_list()[30] is False


class TestCheckExits:
    @pytest.fixture
    def pos_long(self) -> Position:
        return Position(
            symbol="7203.T",
            entry_date=datetime.date(2023, 2, 1),
            entry_price=1000.0,
            quantity=100,
            direction=Direction.LONG,
            stop_loss=920.0,
            sector="電気機器",
            strategy_name="new_high",
        )

    def test_stop_loss(self, strategy: NewHighStrategy, pos_long: Position) -> None:
        df = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 15)],
                "symbol": ["7203.T"],
                "Open": [920.0],
                "High": [925.0],
                "Low": [915.0],
                "Close": [918.0],
                "Volume": [2000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df})
        assert len(results) == 1
        assert results[0].reason == ExitReason.STOP_LOSS
        assert results[0].quantity == 100

    def test_stop_limit_skip(self, strategy: NewHighStrategy, pos_long: Position) -> None:
        pos_long.entry_price = 1000.0
        pos_long.stop_loss = 920.0
        # Day 1: low(990) > stop(920) → stop未発動
        df1 = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 15)],
                "symbol": ["7203.T"],
                "Open": [1000.0],
                "High": [1010.0],
                "Low": [990.0],
                "Close": [1005.0],
                "Volume": [1000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df1})
        assert len(results) == 0
        assert pos_long.stop_loss_hit is False
        # Day 2: open(800)がstop(920)を下回るギャップダウン → ストップ安スキップ
        df2 = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 16)],
                "symbol": ["7203.T"],
                "Open": [800.0],
                "High": [810.0],
                "Low": [790.0],
                "Close": [805.0],
                "Volume": [3000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df2})
        assert len(results) == 0
        assert pos_long.stop_loss_hit is True
        # Day 3: stop_loss_hit=True → 翌日寄付で強制決済
        df3 = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 17)],
                "symbol": ["7203.T"],
                "Open": [850.0],
                "High": [860.0],
                "Low": [840.0],
                "Close": [855.0],
                "Volume": [2000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df3})
        assert len(results) == 1
        assert results[0].reason == ExitReason.STOP_LOSS
        assert pos_long.stop_loss_hit is False

    def test_take_profit(self, strategy: NewHighStrategy, pos_long: Position) -> None:
        df = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 15)],
                "symbol": ["7203.T"],
                "Open": [1200.0],
                "High": [1210.0],
                "Low": [1190.0],
                "Close": [1205.0],
                "Volume": [2000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df})
        tp = [r for r in results if r.reason == ExitReason.TAKE_PROFIT]
        assert len(tp) == 1
        assert tp[0].quantity == 50
        assert pos_long.half_taken is True
        assert pos_long.quantity == 50

    def test_no_double_tp(self, strategy: NewHighStrategy, pos_long: Position) -> None:
        pos_long.half_taken = True
        pos_long.quantity = 50
        df = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 15)],
                "symbol": ["7203.T"],
                "Open": [1210.0],
                "High": [1220.0],
                "Low": [1200.0],
                "Close": [1215.0],
                "Volume": [2000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df})
        tp = [r for r in results if r.reason == ExitReason.TAKE_PROFIT]
        assert len(tp) == 0

    def test_trailing(self, strategy: NewHighStrategy, pos_long: Position) -> None:
        pos_long.half_taken = True
        pos_long.quantity = 50
        pos_long.highest_price = 1200.0
        df = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 15)],
                "symbol": ["7203.T"],
                "Open": [1140.0],
                "High": [1150.0],
                "Low": [1130.0],
                "Close": [1140.0],
                "Volume": [2000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df})
        ts = [r for r in results if r.reason == ExitReason.TRAILING_STOP]
        assert len(ts) == 1
        assert ts[0].quantity == 50

    def test_earnings_straddle(self, strategy: NewHighStrategy, pos_long: Position) -> None:
        pos_long.next_earnings_date = datetime.date(2023, 2, 17)
        df = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 16)],
                "symbol": ["7203.T"],
                "Open": [1050.0],
                "High": [1060.0],
                "Low": [1040.0],
                "Close": [1050.0],
                "Volume": [2000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df})
        er = [r for r in results if r.reason == ExitReason.EARNINGS]
        assert len(er) == 1
        assert er[0].quantity == 100

    def test_earnings_profit_ok(self, strategy: NewHighStrategy, pos_long: Position) -> None:
        pos_long.next_earnings_date = datetime.date(2023, 2, 17)
        df = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 2, 16)],
                "symbol": ["7203.T"],
                "Open": [1120.0],
                "High": [1130.0],
                "Low": [1110.0],
                "Close": [1120.0],
                "Volume": [2000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df})
        er = [r for r in results if r.reason == ExitReason.EARNINGS]
        assert len(er) == 0

    def test_time_stop(self, strategy: NewHighStrategy, pos_long: Position) -> None:
        pos_long.entry_date = datetime.date(2023, 1, 1)
        df = pl.DataFrame(
            {
                "Date": [datetime.date(2023, 4, 1)],
                "symbol": ["7203.T"],
                "Open": [1050.0],
                "High": [1060.0],
                "Low": [1040.0],
                "Close": [1050.0],
                "Volume": [2000000.0],
            }
        )
        results = strategy.check_exits([pos_long], {"7203.T": df})
        time_r = [r for r in results if r.reason == ExitReason.TIME_STOP]
        assert len(time_r) == 1


class TestCalculateSize:
    def test_normal(self, strategy: NewHighStrategy) -> None:
        qty = strategy.calculate_size(1_000_000, 1000.0, 920.0)
        # max_position_pct(20%)制限: qty=min(250, 200)=200, min_qty=100
        assert qty == 200

    def test_risk_limit(self, strategy: NewHighStrategy) -> None:
        qty = strategy.calculate_size(1_000_000, 1000.0, 920.0)
        assert qty <= 200

    def test_min_position(self, strategy: NewHighStrategy) -> None:
        # min_qty=10, qty=20 → returns 20 (min_qty制限未発動)
        qty = strategy.calculate_size(100_000, 1000.0, 920.0)
        assert qty == 20

    def test_zero_capital(self, strategy: NewHighStrategy) -> None:
        qty = strategy.calculate_size(0, 1000.0, 920.0)
        assert qty == 0

    def test_zero_loss(self, strategy: NewHighStrategy) -> None:
        qty = strategy.calculate_size(1_000_000, 1000.0, 1000.0)
        assert qty == 0


class TestShouldTrade:
    @pytest.fixture
    def green_market(self) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "Date": [datetime.date(2024, 1, 15)],
                "Close": [31000.0],
                "VI_Close": [20.0],
                "HV20": [18.0],
            }
        )

    def test_green(self, strategy: NewHighStrategy, green_market: pl.DataFrame) -> None:
        assert strategy.should_trade(green_market) == MarketCondition.GREEN

    def test_red_vix(self, strategy: NewHighStrategy, green_market: pl.DataFrame) -> None:
        df = green_market.with_columns(pl.lit(30.0).alias("VI_Close"))
        assert strategy.should_trade(df) == MarketCondition.RED

    def test_red_hv(self, green_market: pl.DataFrame) -> None:
        config = {
            **TEST_CONFIG,
            "market_filter": {**TEST_CONFIG["market_filter"], "volatility_source": "hv"},
        }
        strat = NewHighStrategy(config)
        df = green_market.with_columns(pl.lit(30.0).alias("HV20"))
        assert strat.should_trade(df) == MarketCondition.RED

    def test_vix_fallback_hv(self, strategy: NewHighStrategy, green_market: pl.DataFrame) -> None:
        df = green_market.with_columns(pl.lit(None).alias("VI_Close"))
        assert strategy.should_trade(df) == MarketCondition.GREEN

    def test_red_trend(self) -> None:
        # 短周期MAで検証: close(90) < MA3(98.3) → RED
        config = {
            **TEST_CONFIG,
            "market_filter": {**TEST_CONFIG["market_filter"], "trend_ma_period": 3},
        }
        strat = NewHighStrategy(config)
        df = pl.DataFrame(
            {
                "Date": [
                    datetime.date(2024, 1, 1),
                    datetime.date(2024, 1, 2),
                    datetime.date(2024, 1, 3),
                    datetime.date(2024, 1, 4),
                    datetime.date(2024, 1, 5),
                ],
                "Close": [80.0, 100.0, 101.0, 102.0, 103.0],  # row0=80 < MA3(102)
                "VI_Close": [20.0] * 5,
                "HV20": [18.0] * 5,
            }
        )
        assert strat.should_trade(df) == MarketCondition.RED
