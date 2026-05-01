"""Phase 6: main.py CLI テスト"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


class TestCLICommands:
    @patch("main.load_strategy_config")
    @patch("main.cmd_daily")
    def test_daily_command(self, mock_cmd, mock_load):
        mock_load.return_value = ("test_strategy", {"key": "val"})
        from main import cli
        with patch("sys.argv", ["main.py", "daily", "--strategy", "new_high"]):
            cli()
        mock_cmd.assert_called_once()

    @patch("main.cmd_backtest")
    def test_backtest_command(self, mock_cmd):
        from main import cli
        with patch("sys.argv", ["main.py", "backtest", "--strategy", "new_high",
                                "--start", "2024-01-01", "--end", "2024-06-30"]):
            cli()
        mock_cmd.assert_called_once()

    @patch("main.cmd_strategies")
    def test_strategies_command(self, mock_cmd):
        from main import cli
        with patch("sys.argv", ["main.py", "strategies"]):
            cli()
        mock_cmd.assert_called_once()

    @patch("main.cmd_portfolio")
    def test_portfolio_command(self, mock_cmd):
        from main import cli
        with patch("sys.argv", ["main.py", "portfolio", "status"]):
            cli()
        mock_cmd.assert_called_once()

    @patch("main.cmd_optimize")
    def test_optimize_command(self, mock_cmd):
        from main import cli
        with patch("sys.argv", ["main.py", "optimize", "--strategy", "new_high",
                                "--param", "entry.volume_multiplier",
                                "--range", "1.0-3.0"]):
            cli()
        mock_cmd.assert_called_once()

    @patch("main.cmd_weekly_review")
    def test_weekly_review_command(self, mock_cmd):
        from main import cli
        with patch("sys.argv", ["main.py", "weekly-review"]):
            cli()
        mock_cmd.assert_called_once()

    @patch("main.cmd_notify")
    def test_notify_command(self, mock_cmd):
        from main import cli
        with patch("sys.argv", ["main.py", "notify", "test"]):
            cli()
        mock_cmd.assert_called_once()

    @patch("main.cmd_fetch_data")
    def test_fetch_data_command(self, mock_cmd):
        from main import cli
        with patch("sys.argv", ["main.py", "fetch-data", "--type", "all"]):
            cli()
        mock_cmd.assert_called_once()

    @patch("main.cmd_fetch_data")
    def test_fetch_data_kabutan_mode_low(self, mock_cmd):
        """--kabutan-mode low が正しく渡される"""
        from main import cli
        with patch("sys.argv", ["main.py", "fetch-data", "--type", "kabutan",
                                "--kabutan-mode", "low"]):
            cli()
        mock_cmd.assert_called_once()
        args = mock_cmd.call_args[0][0]
        assert args.kabutan_mode == "low"

    @patch("main.cmd_fetch_data")
    def test_fetch_data_kabutan_mode_all(self, mock_cmd):
        """--kabutan-mode all が正しく渡される"""
        from main import cli
        with patch("sys.argv", ["main.py", "fetch-data", "--type", "kabutan",
                                "--kabutan-mode", "all"]):
            cli()
        mock_cmd.assert_called_once()
        args = mock_cmd.call_args[0][0]
        assert args.kabutan_mode == "all"

    @patch("main.cmd_fetch_data")
    def test_fetch_data_universe(self, mock_cmd):
        from main import cli
        with patch("sys.argv", ["main.py", "fetch-data", "--type", "universe",
                                "--symbols", "7203.T,9984.T"]):
            cli()
        mock_cmd.assert_called_once()

    def test_unknown_command(self):
        from main import cli
        with patch("sys.argv", ["main.py", "unknown"]):
            with pytest.raises(SystemExit):
                cli()


class TestCmdDaily:
    @patch("cli.config.Path")
    @patch("cli.commands.get_strategy")
    @patch("cli.config.yaml")
    def test_load_strategy_config(self, mock_yaml, mock_get, mock_path):
        mock_yaml.safe_load.return_value = {"key": "val"}
        mock_path.return_value.exists.return_value = True
        mock_path.return_value.read_text.return_value = "content"

        from cli.config import load_strategy_config
        name, config = load_strategy_config("new_high")
        assert name == "new_high"
        assert config == {"key": "val"}

    @patch("cli.config.Path")
    def test_load_strategy_config_not_found(self, mock_path):
        mock_path.return_value.exists.return_value = False
        from cli.config import load_strategy_config
        with pytest.raises(FileNotFoundError):
            load_strategy_config("nonexistent")


class TestParseRange:
    def test_basic_range(self):
        from cli.config import parse_range
        result = parse_range("1.0-3.0", 0.5)
        assert result == [1.0, 1.5, 2.0, 2.5, 3.0]

    def test_default_step(self):
        from cli.config import parse_range
        result = parse_range("0.0-10.0", None)
        assert len(result) == 11  # default step = (10-0)/10 = 1.0

    def test_invalid_format(self):
        from cli.config import parse_range
        with pytest.raises(ValueError):
            parse_range("invalid", 0.5)


class TestKabutanModeToStrategy:
    def test_high(self):
        from cli.helpers import _kabutan_mode_to_strategy
        assert _kabutan_mode_to_strategy("high") == "new_high"

    def test_low(self):
        from cli.helpers import _kabutan_mode_to_strategy
        assert _kabutan_mode_to_strategy("low") == "new_low"

    def test_all(self):
        from cli.helpers import _kabutan_mode_to_strategy
        assert _kabutan_mode_to_strategy("all") == "new_high"

    def test_kabutan_mode_label(self):
        from cli.helpers import _kabutan_mode_label
        assert _kabutan_mode_label("high") == "52週高値"
        assert _kabutan_mode_label("low") == "52週安値"
        assert _kabutan_mode_label("all") == "52週高値+安値"
