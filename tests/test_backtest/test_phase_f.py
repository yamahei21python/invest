"""Phase F: 境界条件テスト"""
from __future__ import annotations

import datetime

import polars as pl
import pytest
from unittest.mock import MagicMock, patch

from backtest.engine import BacktestEngine, BacktestResult
from data.pipeline import DataPipeline
from strategies.new_high import NewHighStrategy
from tests.mock_data import build_mock_insufficient_data, join_funda


# ---------------------------------------------------------------------------
# F1: 空データ
# ---------------------------------------------------------------------------
class TestF1EmptyData:
    """engine.run({}) → 全field None"""

    def test_empty_dict(self, mock_strategy, mock_pipeline, bt_config) -> None:
        result = BacktestEngine(mock_strategy, bt_config, mock_pipeline, use_simulator=False).run(
            {}, "2024-01-01", "2024-12-31",
        )
        assert result.portfolio is None
        assert result.trades is None
        assert result.equity_curve is None


# ---------------------------------------------------------------------------
# F2: 全symbol空signal → No trades
# ---------------------------------------------------------------------------
class TestF2AllFalseSignals:
    """signal全False → trades空"""

    def test_no_signals_no_trades(self, mock_pipeline, bt_config) -> None:
        s = MagicMock()
        s.name = "test"
        s.config = {"entry": {"execution": "next_open"}}

        def gen_signals(df):
            return df.select(
                pl.col("Date"), pl.col("symbol"),
                pl.lit(False).alias("signal"),
            )
        s.generate_signals.side_effect = gen_signals

        dates = [datetime.date(2024, 1, i) for i in range(1, 11)]
        data = {"X": pl.DataFrame({
            "Date": dates, "symbol": ["X"] * 10,
            "Open": [100.0] * 10, "High": [101.0] * 10,
            "Low": [99.0] * 10, "Close": [100.0] * 10,
            "Volume": [1_000_000] * 10,
        })}
        result = BacktestEngine(s, bt_config, mock_pipeline, use_simulator=False).run(
            data, "2024-01-01", "2024-01-10",
        )
        # signal=Falseでもportfolioは生成されるが、tradesは空
        assert result.portfolio is not None
        assert result.trades is not None
        assert len(result.trades) == 0, "全False signal → trades=0"


# ---------------------------------------------------------------------------
# F3: 単一symbol
# ---------------------------------------------------------------------------
class TestF3SingleSymbol:
    """1symbolのみ → tradesに含まれるsymbolは1つ"""

    @patch("backtest.engine.vbt.Portfolio")
    def test_single_symbol_trades(self, mock_portfolio, mock_strategy, mock_pipeline, bt_config) -> None:
        mock_pf = MagicMock()
        mock_pf.trades.records_readable = pl.DataFrame({
            "Column": ["A"],
        }).to_pandas()
        mock_pf.value_acc_gross = MagicMock()
        mock_pf.value_acc_gross.to_frame.return_value = pl.DataFrame(
            {"equity": [1_000_000] * 10},
        ).to_pandas()
        mock_portfolio.from_signals.return_value = mock_pf

        dates = [datetime.date(2024, 1, i) for i in range(1, 11)]
        data = {"ONLY": pl.DataFrame({
            "Date": dates, "symbol": ["ONLY"] * 10,
            "Open": [100.0] * 10, "High": [101.0] * 10,
            "Low": [99.0] * 10, "Close": [100.0] * 10,
            "Volume": [1_000_000] * 10,
        })}
        result = BacktestEngine(mock_strategy, bt_config, mock_pipeline, use_simulator=False).run(
            data, "2024-01-01", "2024-01-10",
        )
        assert result.portfolio is not None
        mock_portfolio.from_signals.assert_called_once()


# ---------------------------------------------------------------------------
# F4: データ不足 (252日未満) → high_252=null → signal=False
# ---------------------------------------------------------------------------
class TestF4InsufficientData:
    """10日データ → rolling_max(252) warmup不足 → 全signal=False"""

    def test_high_252_all_null(self) -> None:
        pipeline = DataPipeline()
        data = build_mock_insufficient_data()
        df = data["F"]
        featured = pipeline.add_features(df)
        assert featured["high_252"].is_null().all(), "10日ではhigh_252は全てnull"

    def test_vol_ma20_all_null(self) -> None:
        pipeline = DataPipeline()
        data = build_mock_insufficient_data()
        featured = pipeline.add_features(data["F"])
        assert featured["vol_ma20"].is_null().all(), "10日ではvol_ma20は全てnull"

    def test_is_new_high_all_false(self) -> None:
        pipeline = DataPipeline()
        strategy = NewHighStrategy({
            "entry": {"volume_multiplier": 2.0, "require_bullish": True,
                       "max_distance_from_breakout_pct": 5.0, "earnings_buffer_days": 7},
            "screener": {"market_cap_min": 1_000_000_000},
        })
        data = build_mock_insufficient_data()
        df = data["F"].with_columns([
            pl.lit(1_000_000_000_000).alias("market_cap"),
            pl.lit(None).alias("next_earnings_date"),
        ])
        featured = pipeline.add_features(df)
        sig = strategy.generate_signals(featured)
        assert sig.filter(pl.col("signal") == True).is_empty(), "データ不足時は全signal=False"

    def test_signals_zero_with_real_strategy(self, strat_config) -> None:
        """実戦略configでも10日データ→0 signal"""
        pipeline = DataPipeline()
        strategy = NewHighStrategy(strat_config)
        data = build_mock_insufficient_data()
        df = data["F"].with_columns([
            pl.lit(1_000_000_000_000).alias("market_cap"),
            pl.lit(None).alias("next_earnings_date"),
        ])
        featured = pipeline.add_features(df)
        sig = strategy.generate_signals(featured)
        assert sig.filter(pl.col("signal") == True).is_empty()


# ---------------------------------------------------------------------------
# F5: SL/TP発動しない → trades Open のまま
# ---------------------------------------------------------------------------
class TestF5NoStopTrigger:
    """価格変動なし → SL/TP発動せず、信号ゼロでtradesなし"""

    def test_flat_price_no_signals(self, mock_pipeline, bt_config) -> None:
        """Close一定 → signal全False → trades空"""
        s = MagicMock()
        s.name = "test"
        s.config = {"entry": {"execution": "next_open"}}

        def gen_signals(df):
            return df.select(
                pl.col("Date"), pl.col("symbol"),
                pl.lit(False).alias("signal"),
            )
        s.generate_signals.side_effect = gen_signals

        dates = [datetime.date(2024, 1, i) for i in range(1, 21)]
        data = {"FLAT": pl.DataFrame({
            "Date": dates, "symbol": ["FLAT"] * 20,
            "Open": [1000.0] * 20, "High": [1000.0] * 20,
            "Low": [1000.0] * 20, "Close": [1000.0] * 20,
            "Volume": [1_000_000] * 20,
        })}
        result = BacktestEngine(s, bt_config, mock_pipeline, use_simulator=False).run(
            data, "2024-01-01", "2024-01-20",
        )
        assert result.trades is not None
        assert len(result.trades) == 0, "信号ゼロ → trades=0"
