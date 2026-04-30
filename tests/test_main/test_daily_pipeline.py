"""Phase 6: cmd_daily データフローテスト"""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock, patch

import polars as pl
import pytest


class TestCmdDailyDataMissing:
    def test_no_universe_file(self) -> None:
        """universe.csv無い→warning"""
        import main as m
        args = MagicMock()
        args.strategy = "new_high"

        with patch("cli.commands.Path") as MockPath:
            MockPath.return_value.exists.return_value = False
            with patch("cli.commands.load_strategy_config") as mock_lsc:
                mock_lsc.return_value = ("new_high", {
                    "screener": {}, "entry": {}, "exit": {}, "risk": {}, "market_filter": {},
                })
                with patch("cli.commands.get_strategy"):
                    with patch("cli.commands.load_global_config") as mock_gc:
                        mock_gc.return_value = {"global": {}, "data": {}}
                        m.cmd_daily(args)

    def test_no_ohlcv_data(self, tmp_path: str) -> None:
        """DataStore空→warning"""
        import main as m
        csv_path = str(tmp_path / "universe.csv")
        pl.DataFrame({
            "code": pl.Series(["7203"], dtype=pl.String),
            "name": ["トヨタ"],
            "sector": ["輸送用機器"],
            "added_at": ["2026-01-01"],
        }).write_csv(csv_path)

        store_dir = str(tmp_path / "store")

        with patch("cli.commands.Path") as MockPath:
            MockPath.return_value.exists.return_value = True
            with patch("cli.commands.pl.read_csv") as mock_read:
                mock_read.return_value = pl.read_csv(
                    csv_path, schema_overrides={"code": pl.String, "added_at": pl.String}
                )
                with patch("data.store.DataStore") as MockStore:
                    mock_store = MagicMock()
                    MockStore.return_value = mock_store
                    mock_store.get_ohlcv_batch.return_value = pl.DataFrame()
                    mock_store.get_fundamentals_batch.return_value = pl.DataFrame()

                    with patch("cli.commands.load_strategy_config") as mock_lsc:
                        mock_lsc.return_value = ("new_high", {
                            "screener": {}, "entry": {}, "exit": {}, "risk": {}, "market_filter": {},
                        })
                        with patch("cli.commands.get_strategy"):
                            with patch("cli.commands.load_global_config") as mock_gc:
                                mock_gc.return_value = {
                                    "global": {"store_dir": store_dir},
                                    "data": {},
                                    "backtest": {"universe": csv_path},
                                }
                                m.cmd_daily(MagicMock(strategy="new_high"))


class TestCmdDailyWithData:
    def test_normal_dataflow(self) -> None:
        """cmd_daily 正常系（全モック）"""
        import main as m

        today = datetime.date.today()
        yesterday = today - datetime.timedelta(days=1)

        df_ohlcv = pl.DataFrame({
            "Date": [yesterday, today],
            "symbol": ["7203.T", "7203.T"],
            "Open": [2500.0, 2600.0],
            "High": [2550.0, 2650.0],
            "Low": [2480.0, 2580.0],
            "Close": [2520.0, 2640.0],
            "Volume": [2_000_000, 3_000_000],
        })
        df_n225 = pl.DataFrame({
            "Date": [yesterday, today],
            "Close": [38000.0, 38200.0],
        })
        df_fund = pl.DataFrame({
            "symbol": ["7203"],
            "sector": ["輸送用機器"],
            "market_cap": [30_000_000_000_000.0],
            "next_earnings_date": [None],
        })

        args = MagicMock()
        args.strategy = "new_high"

        with patch("cli.commands.Path") as MockPath:
            MockPath.return_value.exists.return_value = True
            with patch("cli.commands.pl.read_csv") as mock_read:
                universe = pl.DataFrame({
                    "code": pl.Series(["7203"], dtype=pl.String),
                    "name": ["トヨタ"],
                    "sector": ["輸送用機器"],
                    "added_at": ["2026-04-30"],
                })
                mock_read.return_value = universe

                with patch("data.store.DataStore") as MockStore:
                    mock_store = MagicMock()
                    MockStore.return_value = mock_store
                    mock_store.get_ohlcv_batch.side_effect = [df_ohlcv, df_n225]
                    mock_store.get_fundamentals_batch.return_value = df_fund

                    with patch("data.pipeline.DataPipeline") as MockPipeline:
                        mock_pipeline = MagicMock()
                        MockPipeline.return_value = mock_pipeline

                        def fake_add_features(df):
                            return df.with_columns([
                                pl.lit(2600.0).alias("high_252"),
                                pl.lit(1_500_000.0).alias("vol_ma20"),
                                pl.col("Close") > 2600.0,
                            ])
                        mock_pipeline.add_features.side_effect = fake_add_features

                        def fake_market_data(n225, start, end):
                            return pl.DataFrame({
                                "Date": [today],
                                "Close": [38200.0],
                                "VI_Close": [20.0],
                                "HV20": [15.0],
                            })
                        mock_pipeline.get_market_data.side_effect = fake_market_data

                        with patch("cli.commands.load_strategy_config") as mock_lsc:
                            mock_lsc.return_value = ("new_high", {
                                "screener": {"market_cap_min": 1_000_000_000},
                                "entry": {
                                    "volume_multiplier": 1.5,
                                    "require_bullish": True,
                                    "max_distance_from_breakout_pct": 5.0,
                                    "earnings_buffer_days": 7,
                                },
                                "exit": {},
                                "risk": {},
                                "market_filter": {},
                            })
                            with patch("cli.commands.get_strategy") as mock_get:
                                mock_strategy = MagicMock()
                                mock_get.return_value = mock_strategy
                                from core.models import MarketCondition
                                mock_strategy.should_trade.return_value = MarketCondition.GREEN

                                def fake_signals(df):
                                    return pl.DataFrame({
                                        "Date": [yesterday, today],
                                        "symbol": ["7203.T", "7203.T"],
                                        "signal": [False, True],
                                    })
                                mock_strategy.generate_signals.side_effect = fake_signals

                                with patch("cli.commands.load_global_config") as mock_gc:
                                    mock_gc.return_value = {
                                        "global": {"store_dir": "/tmp/store"},
                                        "data": {},
                                        "backtest": {"universe": "/tmp/universe.csv"},
                                    }
                                    m.cmd_daily(args)

        assert mock_strategy.generate_signals.called
        assert mock_strategy.should_trade.called
