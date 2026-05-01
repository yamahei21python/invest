"""main.py — --market 引数パーステスト。"""
from __future__ import annotations

from unittest.mock import patch


class TestFetchDataMarket:
    @patch("main.cmd_fetch_data")
    def test_fetch_data_market_jp(self, mock_cmd) -> None:
        """--market 未指定 → デフォルト jp"""
        from main import cli

        with patch("sys.argv", ["main.py", "fetch-data", "--type", "all"]):
            cli()
        args = mock_cmd.call_args[0][0]
        assert args.market == "jp"

    @patch("main.cmd_fetch_data")
    def test_fetch_data_market_us(self, mock_cmd) -> None:
        """--market us → args.market == 'us'"""
        from main import cli

        with patch("sys.argv", ["main.py", "fetch-data", "--type", "all", "--market", "us"]):
            cli()
        args = mock_cmd.call_args[0][0]
        assert args.market == "us"

    @patch("main.cmd_fetch_data")
    def test_fetch_data_market_default(self, mock_cmd) -> None:
        """--market 省略 → デフォルト jp"""
        from main import cli

        with patch("sys.argv", ["main.py", "fetch-data", "--type", "all"]):
            cli()
        args = mock_cmd.call_args[0][0]
        assert args.market == "jp"


class TestDailyMarket:
    @patch("main.load_strategy_config", return_value=("us_new_high", {}))
    @patch("main.cmd_daily")
    def test_daily_market_us(self, mock_cmd, mock_load) -> None:
        """daily --market us → args.market == 'us'"""
        from main import cli

        with patch(
            "sys.argv",
            ["main.py", "daily", "--market", "us", "--strategy", "us_new_high"],
        ):
            cli()
        args = mock_cmd.call_args[0][0]
        assert args.market == "us"


class TestBacktestMarket:
    @patch("main.load_strategy_config", return_value=("us_new_high", {}))
    @patch("main.cmd_backtest")
    def test_backtest_market_us(self, mock_cmd, mock_load) -> None:
        """backtest --market us → args.market == 'us'"""
        from main import cli

        with patch(
            "sys.argv",
            [
                "main.py", "backtest", "--market", "us",
                "--strategy", "us_new_high", "--start", "2020-01-01",
            ],
        ):
            cli()
        args = mock_cmd.call_args[0][0]
        assert args.market == "us"


class TestDownloadDataCommand:
    @patch("main.cmd_download_data")
    def test_download_data_command(self, mock_cmd) -> None:
        """download-data サブコマンド → cmd_download_data 呼び出し"""
        from main import cli

        with patch("sys.argv", ["main.py", "download-data"]):
            cli()
        mock_cmd.assert_called_once()
