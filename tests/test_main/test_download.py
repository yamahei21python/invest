"""Phase 6: download-data サブコマンドテスト"""
from __future__ import annotations

import datetime
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import polars as pl
import pytest


def _make_args(**kwargs: object) -> MagicMock:
    """テスト用 argparse.Namespace を生成。"""
    args = MagicMock()
    for k, v in kwargs.items():
        setattr(args, k, v)
    return args


class TestCmdDownloadData:
    """cmd_download_data のテスト。"""

    @patch("cli.commands.subprocess.run")
    def test_no_release(self, mock_run: MagicMock) -> None:
        """gh release view が失敗 → 'No data release found' 出力してreturn。"""
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="not found"
        )

        with patch("cli.commands.load_global_config", return_value={
            "global": {"store_dir": "/tmp/test_store"},
        }):
            with patch("cli.commands.logger") as mock_logger:
                from cli.commands import cmd_download_data
                cmd_download_data(_make_args())

        mock_logger.info.assert_any_call("No data release found")
        assert mock_run.call_count == 1

    @patch("cli.commands.subprocess.run")
    def test_download_success(self, mock_run: MagicMock) -> None:
        """成功パターン: Parquet行数ログ出力確認。"""
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout='{"tagName":"v1.0"}', stderr=""
        )

        import tempfile
        with tempfile.TemporaryDirectory() as tmp_dir:
            store_dir = Path(tmp_dir)
            # テスト用Parquet作成
            dates = [datetime.date(2024, 1, d) for d in range(1, 11)]
            pl.DataFrame({
                "Date": dates,
                "symbol": ["7203.T"] * 10,
                "Open": [100.0] * 10,
                "High": [105.0] * 10,
                "Low": [95.0] * 10,
                "Close": [102.0] * 10,
                "Volume": [1000] * 10,
            }).write_parquet(store_dir / "yahoo_7203.T.parquet")

            dates2 = [datetime.date(2024, 1, d) for d in range(1, 21)]
            pl.DataFrame({
                "Date": dates2,
                "symbol": ["9984.T"] * 20,
                "Open": [5000.0] * 20,
                "High": [5100.0] * 20,
                "Low": [4900.0] * 20,
                "Close": [5050.0] * 20,
                "Volume": [2000] * 20,
            }).write_parquet(store_dir / "yahoo_9984.T.parquet")

            with patch("cli.commands.load_global_config", return_value={
                "global": {"store_dir": str(store_dir)},
            }):
                with patch("cli.commands.logger") as mock_logger:
                    from cli.commands import cmd_download_data
                    cmd_download_data(_make_args())

        # "Done" ログ出力確認
        log_msgs = [str(c) for c in mock_logger.info.call_args_list]
        assert any("Done" in m for m in log_msgs)

        # Parquet行数ログ確認 (2ファイル分)
        row_msgs = [c for c in mock_logger.info.call_args_list
                    if "rows" in str(c)]
        assert len(row_msgs) == 2

    @patch("cli.commands.subprocess.run")
    def test_mkdir_created(self, mock_run: MagicMock) -> None:
        """data/store/ が存在しない場合に自動作成される。"""
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout='{"tagName":"v1.0"}', stderr=""
        )

        import tempfile
        with tempfile.TemporaryDirectory() as tmp_dir:
            store_dir = Path(tmp_dir) / "sub" / "store"
            assert not store_dir.exists()

            with patch("cli.commands.load_global_config", return_value={
                "global": {"store_dir": str(store_dir)},
            }):
                with patch("cli.commands.logger"):
                    from cli.commands import cmd_download_data
                    cmd_download_data(_make_args())

            assert store_dir.exists()
            assert store_dir.is_dir()
