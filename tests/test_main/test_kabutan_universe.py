"""Phase 6: kabutan→universe追記ロジックテスト"""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock, patch

import polars as pl
import pytest

from data.store import DataStore


# ============================================================
# TestGetNewCandidates
# ============================================================

class TestGetNewCandidates:
    def test_filters_existing_codes(self) -> None:
        """未登録コードのみ抽出される"""
        mock_new_highs = pl.DataFrame({
            "code": ["7203", "9984", "1234"],
            "name": ["トヨタ", "ソフトバンク", "新規"],
            "market": ["東証", "東証", "東証"],
            "price": [2500.0, 8000.0, 1000.0],
            "change": [50.0, 100.0, 20.0],
            "change_pct": [2.0, 1.3, 2.0],
            "PER": [10.0, 15.0, 12.0],
            "PBR": [1.0, 2.0, 1.5],
            "yield_pct": [2.5, 1.0, 3.0],
        })
        existing = {"7203", "9984"}

        from data.kabutan import KabutanScraper
        with patch.object(KabutanScraper, "get_new_high_stocks",
                          return_value=mock_new_highs):
            with patch.object(KabutanScraper, "get_fundamentals",
                              return_value={"sector": "電気機器", "market_cap": 500_000_000_000.0, "next_earnings_date": None}):
                store = MagicMock(spec=DataStore)
                ks = KabutanScraper(store, {})
                result = ks.get_new_candidates(existing)

        assert not result.is_empty()
        assert len(result) == 1
        assert result["code"][0] == "1234"
        assert result["sector"][0] == "電気機器"

    def test_all_existing_returns_empty(self) -> None:
        """全銘柄既存なら空DataFrame"""
        mock_new_highs = pl.DataFrame({
            "code": ["7203", "9984"],
            "name": ["トヨタ", "ソフトバンク"],
            "market": ["東証", "東証"],
            "price": [2500.0, 8000.0],
            "change": [50.0, 100.0],
            "change_pct": [2.0, 1.3],
            "PER": [10.0, 15.0],
            "PBR": [1.0, 2.0],
            "yield_pct": [2.5, 1.0],
        })
        existing = {"7203", "9984"}

        from data.kabutan import KabutanScraper
        with patch.object(KabutanScraper, "get_new_high_stocks",
                          return_value=mock_new_highs):
            store = MagicMock(spec=DataStore)
            ks = KabutanScraper(store, {})
            result = ks.get_new_candidates(existing)

        assert result.is_empty()

    def test_empty_high_list_returns_empty(self) -> None:
        """新高値なし空リストなら空DataFrame"""
        from data.kabutan import KabutanScraper
        with patch.object(KabutanScraper, "get_new_high_stocks",
                          return_value=pl.DataFrame()):
            store = MagicMock(spec=DataStore)
            ks = KabutanScraper(store, {})
            result = ks.get_new_candidates(set())
        assert result.is_empty()


# ============================================================
# TestUniverseUpdate
# ============================================================

class TestUniverseUpdate:
    def test_add_new_code(self, tmp_path: str) -> None:
        """新規コードが追記される"""
        from cli.universe import _update_universe_from_kabutan

        csv_path = str(tmp_path / "universe.csv")
        existing = pl.DataFrame({
            "code": pl.Series(["7203"], dtype=pl.String),
            "name": ["トヨタ"],
            "sector": ["輸送用機器"],
            "source": ["high"],
            "added_at": ["2026-01-01"],
        })
        existing.write_csv(csv_path)

        config = {
            "backtest": {"universe": csv_path},
            "data": {"request_interval": 0.01, "max_universe_size": 500},
        }
        store = MagicMock(spec=DataStore)
        store.has_fundamentals.return_value = True
        store.save_fundamentals = MagicMock()

        # _update_universe_from_kabutan 内の KabutanScraper / YahooFetcher をモック
        with patch("data.kabutan.KabutanScraper") as MockKS:
            mock_ks = MagicMock()
            MockKS.return_value = mock_ks

            mock_ks.get_stocks.return_value = pl.DataFrame({
                "code": ["7203", "9984"],
                "name": ["トヨタ", "ソフトバンク"],
                "market": ["東証", "東証"],
                "price": [2500.0, 8000.0],
                "change": [50.0, 100.0],
                "change_pct": [2.0, 1.3],
                "PER": [10.0, 15.0],
                "PBR": [1.0, 2.0],
                "yield_pct": [2.5, 1.0],
            })
            mock_ks.get_fundamentals.return_value = {
                "sector": "情報・通信業",
                "market_cap": 10_000_000_000_000.0,
                "next_earnings_date": None,
            }

            with patch("data.yahoo.YahooFetcher") as MockYF:
                mock_yf = MagicMock()
                MockYF.return_value = mock_yf
                mock_yf.get_ohlcv.return_value = pl.DataFrame({
                    "Date": [datetime.date(2026, 4, 1)],
                    "symbol": ["9984.T"],
                    "Close": [8000.0],
                })

                _update_universe_from_kabutan(store, config)

        result = pl.read_csv(csv_path, schema_overrides={"code": pl.String, "added_at": pl.String})
        assert len(result) == 2
        codes = result["code"].to_list()
        assert "7203" in codes
        assert "9984" in codes
        today = datetime.date.today().isoformat()
        assert all(added == today for added in result["added_at"].to_list())

    def test_max_universe_culling(self, tmp_path: str) -> None:
        """501行→500行に削減（古いadded_atの行が削除）"""
        from cli.universe import _update_universe_from_kabutan

        csv_path = str(tmp_path / "universe.csv")
        old_rows = pl.DataFrame({
            "code": pl.Series([f"{1000 + i}" for i in range(500)], dtype=pl.String),
            "name": [f"銘柄{i}" for i in range(500)],
            "sector": ["電気機器"] * 500,
            "source": ["high"] * 500,
            "added_at": ["2026-01-01"] * 500,
        })
        new_row = pl.DataFrame({
            "code": pl.Series(["9999"], dtype=pl.String),
            "name": ["新銘柄"],
            "sector": ["情報・通信業"],
            "source": ["high"],
            "added_at": ["2026-04-30"],
        })
        pl.concat([old_rows, new_row], how="vertical").write_csv(csv_path)

        config = {
            "backtest": {"universe": csv_path},
            "data": {"request_interval": 0.01, "max_universe_size": 500},
        }
        store = MagicMock(spec=DataStore)
        store.has_fundamentals.return_value = True
        store.save_fundamentals = MagicMock()

        with patch("data.kabutan.KabutanScraper") as MockKS:
            mock_ks = MagicMock()
            MockKS.return_value = mock_ks
            mock_ks.get_stocks.return_value = pl.DataFrame({
                "code": ["9999"],
                "name": ["新銘柄"],
                "market": ["東証"],
                "price": [1000.0],
                "change": [10.0],
                "change_pct": [1.0],
                "PER": [10.0],
                "PBR": [1.0],
                "yield_pct": [2.0],
            })
            mock_ks.get_fundamentals.return_value = {
                "sector": "情報・通信業",
                "market_cap": 1_000_000_000_000.0,
                "next_earnings_date": None,
            }

            with patch("data.yahoo.YahooFetcher") as MockYF:
                mock_yf = MagicMock()
                MockYF.return_value = mock_yf
                mock_yf.get_ohlcv.return_value = pl.DataFrame()

                _update_universe_from_kabutan(store, config)

        result = pl.read_csv(csv_path, schema_overrides={"code": pl.String, "added_at": pl.String})
        assert len(result) == 500
        assert "9999" in result["code"].to_list()

    def test_empty_high_list_skips(self, tmp_path: str) -> None:
        """新高値リスト空ならスキップ"""
        from cli.universe import _update_universe_from_kabutan

        csv_path = str(tmp_path / "universe.csv")
        pl.DataFrame({
            "code": pl.Series(["7203"], dtype=pl.String),
            "name": ["トヨタ"],
            "sector": ["輸送用機器"],
            "added_at": ["2026-01-01"],
        }).write_csv(csv_path)

        config = {
            "backtest": {"universe": csv_path},
            "data": {},
        }
        store = MagicMock(spec=DataStore)

        with patch("data.kabutan.KabutanScraper") as MockKS:
            mock_ks = MagicMock()
            MockKS.return_value = mock_ks
            mock_ks.get_stocks.return_value = pl.DataFrame()

            _update_universe_from_kabutan(store, config)

        result = pl.read_csv(csv_path, schema_overrides={"code": pl.String, "added_at": pl.String})
        assert len(result) == 1


# ============================================================
# TestEnsureExistingFundamentals
# ============================================================

class TestEnsureExistingFundamentals:
    def test_initializes_when_empty(self, tmp_path: str) -> None:
        """fundamentals未存在時、初期化実行される"""
        from cli.universe import _ensure_existing_fundamentals
        store_dir = str(tmp_path / "store")
        csv_path = str(tmp_path / "universe.csv")
        pl.DataFrame({
            "code": pl.Series(["7203"], dtype=pl.String),
            "name": ["トヨタ"],
            "sector": ["輸送用機器"],
            "added_at": ["2026-01-01"],
        }).write_csv(csv_path)

        store = DataStore(store_dir)
        assert not store.has_fundamentals()

        _ensure_existing_fundamentals(store, csv_path)

        assert store.has_fundamentals()
        fund = store.get_fundamentals("7203")
        assert fund is not None
        assert fund["sector"] == "輸送用機器"
        assert fund["market_cap"] == 1_000_000_000_000.0

    def test_skips_when_exists(self, tmp_path: str) -> None:
        """既存fundamentals時、スキップ"""
        from cli.universe import _ensure_existing_fundamentals
        store_dir = str(tmp_path / "store")
        csv_path = str(tmp_path / "universe.csv")
        pl.DataFrame({
            "code": pl.Series(["7203"], dtype=pl.String),
            "name": ["トヨタ"],
            "sector": ["輸送用機器"],
            "added_at": ["2026-01-01"],
        }).write_csv(csv_path)

        store = DataStore(store_dir)
        _ensure_existing_fundamentals(store, csv_path)
        assert store.has_fundamentals()

        _ensure_existing_fundamentals(store, csv_path)
        fund = store.get_fundamentals("7203")
        assert fund is not None

    def test_skips_when_no_universe(self, tmp_path: str) -> None:
        """universe.csv無いときはスキップ"""
        from cli.universe import _ensure_existing_fundamentals
        store_dir = str(tmp_path / "store")
        store = DataStore(store_dir)
        _ensure_existing_fundamentals(store, "/nonexistent/universe.csv")
        assert not store.has_fundamentals()


# ============================================================
# TestResolveUniversePath
# ============================================================

class TestResolveUniversePath:
    def test_default_path(self) -> None:
        from cli.universe import _resolve_universe_path
        path = _resolve_universe_path({})
        assert path == "config/universe.csv"

    def test_backtest_path(self) -> None:
        from cli.universe import _resolve_universe_path
        path = _resolve_universe_path({"backtest": {"universe": "/tmp/test.csv"}})
        assert path == "/tmp/test.csv"

    def test_global_path_overrides(self) -> None:
        from cli.universe import _resolve_universe_path
        path = _resolve_universe_path({
            "global": {"universe_path": "/global/test.csv"},
            "backtest": {"universe": "/bt/test.csv"},
        })
        assert path == "/global/test.csv"

    def test_market_us_ignores_config(self) -> None:
        """market=us → configパス無視で config/universe_us.csv。"""
        from cli.universe import _resolve_universe_path
        path = _resolve_universe_path(
            {"backtest": {"universe": "/tmp/jp.csv"}},
            market="us",
        )
        assert path == "config/universe_us.csv"
