"""Phase 7.2: UniverseManager market切替テスト"""
from __future__ import annotations

import datetime
import polars as pl
import pytest
from pytest_mock import MockerFixture

from data.store import DataStore
from data.universe import UniverseManager, UpdateResult


class TestParseMarketCap:
    def test_billions(self) -> None:
        from data.universe import UniverseManager
        assert UniverseManager._parse_market_cap("4872.64B") == 4872.64e9

    def test_millions(self) -> None:
        from data.universe import UniverseManager
        assert UniverseManager._parse_market_cap("500.00M") == 500e6

    def test_trillions(self) -> None:
        from data.universe import UniverseManager
        assert UniverseManager._parse_market_cap("2.5T") == 2.5e12

    def test_empty(self) -> None:
        from data.universe import UniverseManager
        assert UniverseManager._parse_market_cap("") is None

    def test_dash(self) -> None:
        from data.universe import UniverseManager
        assert UniverseManager._parse_market_cap("-") is None

    def test_invalid(self) -> None:
        from data.universe import UniverseManager
        assert UniverseManager._parse_market_cap("N/A") is None


class TestUpdateFromSource:
    def test_jp_dispatches_to_kabutan(self, tmp_path: str, mocker: MockerFixture) -> None:
        """market=jp → update_from_kabutan 呼び出し"""
        store = DataStore(store_dir=str(tmp_path))
        manager = UniverseManager(store, {"data": {}})
        mock_kabutan = mocker.patch.object(manager, "update_from_kabutan", return_value=UpdateResult(added=5))
        result = manager.update_from_source("high", "jp")
        mock_kabutan.assert_called_once_with("high")
        assert result.added == 5

    def test_us_dispatches_to_finviz(self, tmp_path: str, mocker: MockerFixture) -> None:
        """market=us → _update_from_finviz 呼び出し"""
        store = DataStore(store_dir=str(tmp_path))
        manager = UniverseManager(store, {"data": {}})
        mock_finviz = mocker.patch.object(manager, "_update_from_finviz", return_value=UpdateResult(added=10))
        result = manager.update_from_source("low", "us")
        mock_finviz.assert_called_once_with("low")
        assert result.added == 10


class TestUpdateUniversePathResolution:
    def test_jp_uses_config_path(self, tmp_path: str) -> None:
        """market=jp → UniverseManager.update_from_source("high", "jp") 呼び出し。"""
        from cli.universe import _update_universe
        from unittest.mock import MagicMock, patch

        config = {"backtest": {"universe": str(tmp_path / "test.csv")}, "data": {}}
        store = DataStore(store_dir=str(tmp_path))

        with patch("cli.universe.UniverseManager") as MockMgr:
            mock_inst = MagicMock()
            MockMgr.return_value = mock_inst
            mock_inst.update_from_source.return_value = UpdateResult(added=1)
            _update_universe(store, config, mode="high", market="jp")
            mock_inst.update_from_source.assert_called_once_with("high", "jp")

    def test_us_calls_with_market_us(self, tmp_path: str) -> None:
        """market=us → UniverseManager.update_from_source("high", "us") 呼び出し。"""
        from cli.universe import _update_universe
        from unittest.mock import MagicMock, patch

        config = {"data": {}}
        store = DataStore(store_dir=str(tmp_path))

        with patch("cli.universe.UniverseManager") as MockMgr:
            mock_inst = MagicMock()
            MockMgr.return_value = mock_inst
            mock_inst.update_from_source.return_value = UpdateResult(added=1)
            _update_universe(store, config, mode="high", market="us")
            mock_inst.update_from_source.assert_called_once_with("high", "us")