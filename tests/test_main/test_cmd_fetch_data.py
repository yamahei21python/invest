"""cli/commands.py — cmd_fetch_data market別ディスパッチテスト。"""
from __future__ import annotations

import argparse
from unittest.mock import MagicMock, patch

import polars as pl


def _mock_global_config(tmp_path) -> dict:
    """load_global_config 用の共通モック戻り値。"""
    return {
        "global": {"store_dir": str(tmp_path)},
        "data": {"request_interval": 0},
    }


class TestMarketKabutanDispatch:
    def test_market_jp_uses_kabutan(self, tmp_path) -> None:
        """--market jp --type kabutan → KabutanScraper 使用"""
        from cli.commands import cmd_fetch_data

        with (
            patch("cli.commands.load_global_config", return_value=_mock_global_config(tmp_path)),
            patch("cli.commands._update_universe"),
            patch("data.kabutan.KabutanScraper") as mock_kab,
            patch("data.finviz.FinvizScraper") as mock_fv,
        ):
            mock_kab_inst = MagicMock()
            mock_kab_inst.get_stocks.return_value = pl.DataFrame()
            mock_kab.return_value = mock_kab_inst

            args = argparse.Namespace(
                type="kabutan", market="jp", kabutan_mode="high",
                start="2020-01-01", end=None, symbols=None,
            )
            cmd_fetch_data(args)
            mock_kab.assert_called_once()
            mock_fv.assert_not_called()

    def test_market_us_uses_finviz(self, tmp_path) -> None:
        """--market us --type kabutan → FinvizScraper 使用、KabutanScraper不使用"""
        from cli.commands import cmd_fetch_data

        with (
            patch("cli.commands.load_global_config", return_value=_mock_global_config(tmp_path)),
            patch("cli.commands._update_universe"),
            patch("data.kabutan.KabutanScraper") as mock_kab,
            patch("data.finviz.FinvizScraper") as mock_fv,
        ):
            mock_fv_inst = MagicMock()
            mock_fv_inst.get_stocks.return_value = pl.DataFrame()
            mock_fv.return_value = mock_fv_inst

            args = argparse.Namespace(
                type="kabutan", market="us", kabutan_mode="high",
                start="2020-01-01", end=None, symbols=None,
            )
            cmd_fetch_data(args)
            mock_fv.assert_called_once()
            mock_kab.assert_not_called()


class TestMarketVIBypass:
    def test_market_us_skips_vi(self, tmp_path) -> None:
        """--market us --type all → NikkeiVIFetcher 呼ばれない"""
        from cli.commands import cmd_fetch_data

        with (
            patch("cli.commands.load_global_config", return_value=_mock_global_config(tmp_path)),
            patch("cli.commands._update_universe"),
            patch("data.vi.NikkeiVIFetcher") as mock_vi,
            patch("data.yahoo.YahooFetcher") as mock_yf,
            patch("data.finviz.FinvizScraper") as mock_fv,
        ):
            mock_yf_inst = MagicMock()
            mock_yf_inst.get_index_by_range.return_value = pl.DataFrame()
            mock_yf.return_value = mock_yf_inst

            mock_fv_inst = MagicMock()
            mock_fv_inst.get_stocks.return_value = pl.DataFrame()
            mock_fv.return_value = mock_fv_inst

            args = argparse.Namespace(
                type="all", market="us", kabutan_mode="high",
                start="2020-01-01", end=None, symbols=None,
            )
            cmd_fetch_data(args)
            mock_vi.assert_not_called()


class TestMarketIndexDispatch:
    def test_market_jp_fetches_n225(self, tmp_path) -> None:
        """--market jp --type index → get_index_by_range('^N225') 呼ばれる"""
        from cli.commands import cmd_fetch_data

        with (
            patch("cli.commands.load_global_config", return_value=_mock_global_config(tmp_path)),
            patch("cli.commands._update_universe"),
            patch("data.yahoo.YahooFetcher") as mock_yf,
        ):
            mock_yf_inst = MagicMock()
            mock_yf_inst.get_index_by_range.return_value = pl.DataFrame()
            mock_yf.return_value = mock_yf_inst

            args = argparse.Namespace(
                type="index", market="jp", kabutan_mode="high",
                start="2020-01-01", end=None, symbols=None,
            )
            cmd_fetch_data(args)
            calls = [c.args[0] for c in mock_yf_inst.get_index_by_range.call_args_list]
            assert "^N225" in calls

    def test_market_us_fetches_gspc_and_vix(self, tmp_path) -> None:
        """--market us --type index → ^GSPC と ^VIX 両方取得"""
        from cli.commands import cmd_fetch_data

        with (
            patch("cli.commands.load_global_config", return_value=_mock_global_config(tmp_path)),
            patch("cli.commands._update_universe"),
            patch("data.yahoo.YahooFetcher") as mock_yf,
        ):
            mock_yf_inst = MagicMock()
            mock_yf_inst.get_index_by_range.return_value = pl.DataFrame()
            mock_yf.return_value = mock_yf_inst

            args = argparse.Namespace(
                type="index", market="us", kabutan_mode="high",
                start="2020-01-01", end=None, symbols=None,
            )
            cmd_fetch_data(args)
            calls = [c.args[0] for c in mock_yf_inst.get_index_by_range.call_args_list]
            assert "^GSPC" in calls
            assert "^VIX" in calls
