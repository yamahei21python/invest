"""Phase 6: cmd_backtest DataStore連携テスト"""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock, patch

import polars as pl
import pytest


class TestCmdBacktestDataMissing:
    def test_missing_universe_file(self) -> None:
        """universe.csv 無し → sys.exit(1)"""
        import main as m
        args = MagicMock()
        args.strategy = "new_high"
        args.start = "2024-01-01"
        args.end = "2024-06-30"

        with patch("cli.commands.Path") as MockPath:
            MockPath.return_value.exists.return_value = False
            with patch("cli.commands.load_strategy_config") as mock_lsc:
                mock_lsc.return_value = ("new_high", {"screener": {}, "entry": {}, "exit": {}, "risk": {}, "market_filter": {}})
                with patch("cli.commands.load_global_config") as mock_gc:
                    mock_gc.return_value = {
                        "global": {"store_dir": "/tmp/store"},
                        "data": {},
                        "backtest": {"universe": "/nonexistent/universe.csv"},
                    }
                    with pytest.raises(SystemExit):
                        m.cmd_backtest(args)

    def test_empty_universe_file(self, tmp_path: str) -> None:
        """universe.csv 空 → sys.exit(1)"""
        import main as m
        csv_path = str(tmp_path / "universe.csv")
        pl.DataFrame({"code": pl.Series([], dtype=pl.String), "name": pl.Series([], dtype=pl.String), "sector": pl.Series([], dtype=pl.String), "added_at": pl.Series([], dtype=pl.String)}).write_csv(csv_path)

        args = MagicMock()
        args.strategy = "new_high"
        args.start = "2024-01-01"
        args.end = "2024-06-30"

        with patch("cli.commands.Path") as MockPath:
            MockPath.return_value.exists.return_value = True
            with patch("cli.commands.pl.read_csv") as mock_read:
                mock_read.return_value = pl.read_csv(csv_path, schema_overrides={"code": pl.String, "added_at": pl.String})
                with patch("cli.commands.load_strategy_config") as mock_lsc:
                    mock_lsc.return_value = ("new_high", {})
                    with patch("cli.commands.load_global_config") as mock_gc:
                        mock_gc.return_value = {"global": {"store_dir": "/tmp/store"}, "data": {}, "backtest": {"universe": csv_path}}
                        with pytest.raises(SystemExit):
                            m.cmd_backtest(args)

    def test_empty_ohlcv_data(self, tmp_path: str) -> None:
        """DataStore OHLCV 空 → early return (engine.run 呼ばれない)"""
        import main as m

        _universe_data = pl.DataFrame({
            "code": pl.Series(["7203"], dtype=pl.String),
            "name": ["トヨタ"],
            "sector": ["輸送用機器"],
            "added_at": ["2026-01-01"],
        })

        args = MagicMock()
        args.strategy = "new_high"
        args.start = "2024-01-01"
        args.end = "2024-06-30"

        with patch("cli.commands.Path") as MockPath:
            MockPath.return_value.exists.return_value = True
            with patch("cli.commands.pl.read_csv") as mock_read:
                mock_read.return_value = _universe_data
                with patch("data.store.DataStore") as MockStore:
                    mock_store = MagicMock()
                    MockStore.return_value = mock_store
                    mock_store.get_ohlcv_batch.return_value = pl.DataFrame()
                    mock_store.get_fundamentals_batch.return_value = pl.DataFrame()

                    with patch("cli.commands._ensure_existing_fundamentals"):
                        with patch("cli.commands.load_strategy_config") as mock_lsc:
                            mock_lsc.return_value = ("new_high", {"screener": {}, "entry": {}, "exit": {}, "risk": {}, "market_filter": {}})
                            with patch("cli.commands.get_strategy") as mock_get:
                                mock_strategy = MagicMock()
                                mock_get.return_value = mock_strategy
                                with patch("backtest.engine.BacktestEngine") as MockEngine:
                                    mock_engine = MagicMock()
                                    MockEngine.return_value = mock_engine
                                    mock_result = MagicMock()
                                    mock_result.portfolio = None
                                    mock_engine.run.return_value = mock_result

                                    with patch("cli.commands.load_global_config") as mock_gc:
                                        mock_gc.return_value = {
                                            "global": {"store_dir": str(tmp_path / "store")},
                                            "data": {},
                                            "backtest": {"universe": str(tmp_path / "universe.csv")},
                                        }
                                        m.cmd_backtest(args)

        mock_engine.run.assert_not_called()


class TestCmdBacktestWithData:
    @staticmethod
    def _make_universe(csv_path: str, codes: list[str], names: list[str], sectors: list[str]) -> pl.DataFrame:
        """universe.csv を tmp に書き込み & テスト用DataFrameを返す"""
        df = pl.DataFrame({
            "code": pl.Series(codes, dtype=pl.String),
            "name": names,
            "sector": sectors,
            "added_at": ["2026-01-01"] * len(codes),
        })
        df.write_csv(csv_path)
        return df

    def _run_backtest(self, tmp_path, df_ohlcv, df_fund, universe_df):
        """cmd_backtest 呼出の共通ヘルパー"""
        import main as m
        csv_path = str(tmp_path / "universe.csv")
        universe_df.write_csv(csv_path)

        args = MagicMock()
        args.strategy = "new_high"
        args.start = "2024-01-01"
        args.end = "2024-06-30"
        args.output = None

        with patch("cli.commands.Path") as MockPath:
            MockPath.return_value.exists.return_value = True
            with patch("data.store.DataStore") as MockStore:
                mock_store = MagicMock()
                MockStore.return_value = mock_store
                mock_store.get_ohlcv_batch.return_value = df_ohlcv
                mock_store.get_fundamentals_batch.return_value = df_fund

                with patch("cli.commands._ensure_existing_fundamentals"):
                    with patch("cli.commands.load_strategy_config") as mock_lsc:
                        mock_lsc.return_value = ("new_high", {"screener": {}, "entry": {}, "exit": {}, "risk": {}, "market_filter": {}})
                        with patch("cli.commands.get_strategy") as mock_get:
                            mock_strategy = MagicMock()
                            mock_get.return_value = mock_strategy
                            with patch("backtest.engine.BacktestEngine") as MockEngine:
                                mock_engine = MagicMock()
                                MockEngine.return_value = mock_engine
                                mock_result = MagicMock()
                                mock_result.portfolio = MagicMock()
                                mock_engine.run.return_value = mock_result

                                with patch("backtest.analyzer.BacktestAnalyzer") as MockAnalyzer:
                                    mock_analyzer = MagicMock()
                                    MockAnalyzer.return_value = mock_analyzer
                                    mock_report = MagicMock()
                                    mock_report.total_return = 5.0
                                    mock_report.max_drawdown = -3.0
                                    mock_report.sharpe_ratio = 1.2
                                    mock_report.win_rate = 50.0
                                    mock_report.profit_factor = 2.0
                                    mock_report.total_trades = 10
                                    mock_analyzer.analyze.return_value = mock_report
                                    mock_analyzer.check_kpi.return_value = {"pf": True}

                                    with patch("cli.commands.load_global_config") as mock_gc:
                                        mock_gc.return_value = {"global": {"store_dir": str(tmp_path / "store")}, "data": {}, "backtest": {"universe": csv_path}}
                                        m.cmd_backtest(args)

        return mock_engine, mock_analyzer

    def test_backtest_no_fundamentals(self, tmp_path: str) -> None:
        """fundamentals 空 → ダミー値で代替して動作継続"""
        universe_df = self._make_universe(
            str(tmp_path / "universe.csv"),
            ["7203"], ["トヨタ"], ["輸送用機器"],
        )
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
        df_fund = pl.DataFrame()  # 空 → ダミー

        mock_engine, _ = self._run_backtest(tmp_path, df_ohlcv, df_fund, universe_df)
        mock_engine.run.assert_called_once()

    def test_backtest_with_fundamentals(self, tmp_path: str) -> None:
        """OHLCV + fundamentals 正常系"""
        universe_df = self._make_universe(
            str(tmp_path / "universe.csv"),
            ["7203"], ["トヨタ"], ["輸送用機器"],
        )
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
        df_fund = pl.DataFrame({
            "symbol": ["7203"],
            "sector": ["輸送用機器"],
            "market_cap": [30_000_000_000_000.0],
            "next_earnings_date": [None],
        })

        mock_engine, mock_analyzer = self._run_backtest(tmp_path, df_ohlcv, df_fund, universe_df)
        mock_engine.run.assert_called_once()
        mock_analyzer.analyze.assert_called_once()
        mock_analyzer.check_kpi.assert_called_once()

    def test_backtest_multiple_symbols(self, tmp_path: str) -> None:
        """複数銘柄 → per-symbol dict 構築 + engine.run に渡される"""
        universe_df = self._make_universe(
            str(tmp_path / "universe.csv"),
            ["7203", "9984"], ["トヨタ", "ソフトバンク"], ["輸送用機器", "情報・通信業"],
        )
        today = datetime.date.today()
        yesterday = today - datetime.timedelta(days=1)
        df_ohlcv = pl.DataFrame({
            "Date": [yesterday, today, yesterday, today],
            "symbol": ["7203.T", "7203.T", "9984.T", "9984.T"],
            "Open": [2500.0, 2600.0, 5000.0, 5100.0],
            "High": [2550.0, 2650.0, 5050.0, 5150.0],
            "Low": [2480.0, 2580.0, 4950.0, 5050.0],
            "Close": [2520.0, 2640.0, 5020.0, 5120.0],
            "Volume": [2_000_000, 3_000_000, 500_000, 600_000],
        })
        df_fund = pl.DataFrame({
            "symbol": ["7203", "9984"],
            "sector": ["輸送用機器", "情報・通信業"],
            "market_cap": [30_000_000_000_000.0, 15_000_000_000_000.0],
            "next_earnings_date": [None, None],
        })

        mock_engine, _ = self._run_backtest(tmp_path, df_ohlcv, df_fund, universe_df)
        mock_engine.run.assert_called_once()
        call_args = mock_engine.run.call_args[0]
        data_arg = call_args[0]  # 第一引数: data dict
        assert "7203.T" in data_arg
        assert "9984.T" in data_arg
