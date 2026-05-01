"""UniverseManager 単体テスト — _resolve_path / _update_existing / _add_new_codes / trim_to_max."""
from __future__ import annotations

import datetime

import polars as pl
import pytest
from pytest_mock import MockerFixture

from data.store import DataStore
from data.universe import UniverseManager, UpdateResult


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def manager(tmp_path: str) -> UniverseManager:
    store = DataStore(store_dir=str(tmp_path))
    return UniverseManager(store, {"data": {}})


@pytest.fixture
def sample_universe() -> pl.DataFrame:
    return pl.DataFrame({
        "code": ["7203", "9984", "6758"],
        "name": ["トヨタ", "ソフトバンク", "ソニー"],
        "sector": ["輸送用機器", "情報・通信", "電気機器"],
        "source": ["high", "high", "low"],
        "added_at": ["2024-01-01", "2024-01-02", "2024-01-03"],
    })


def _seed_universe(manager: UniverseManager, df: pl.DataFrame) -> None:
    """manager に universe.csv を事前書込。"""
    manager.save(df)


# ---------------------------------------------------------------------------
# _resolve_path
# ---------------------------------------------------------------------------

class TestResolvePath:
    def test_global_universe_path_priority(self, tmp_path: str) -> None:
        """global.universe_path が最優先。"""
        cfg = {"global": {"universe_path": "custom/path.csv"}, "backtest": {"universe": "bt/path.csv"}}
        m = UniverseManager.__new__(UniverseManager)
        m._config = cfg
        assert m._resolve_path() == "custom/path.csv"

    def test_backtest_universe_fallback(self, tmp_path: str) -> None:
        """global が無い → backtest.universe。"""
        cfg = {"backtest": {"universe": "bt/path.csv"}}
        m = UniverseManager.__new__(UniverseManager)
        m._config = cfg
        assert m._resolve_path() == "bt/path.csv"

    def test_default_fallback(self, tmp_path: str) -> None:
        """両方無い → デフォルト config/universe.csv。"""
        cfg = {}
        m = UniverseManager.__new__(UniverseManager)
        m._config = cfg
        assert m._resolve_path() == "config/universe.csv"


# ---------------------------------------------------------------------------
# _update_existing
# ---------------------------------------------------------------------------

class TestUpdateExisting:
    def test_updates_added_at(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """fetched_codes に含まれる既存コードの added_at が今日に更新される。"""
        _seed_universe(manager, sample_universe)
        fetched = {"7203", "9984"}
        today = datetime.date.today().isoformat()
        stocks = pl.DataFrame({"code": list(fetched)})
        result = manager._update_existing(sample_universe, fetched, today, stocks)
        updated_rows = result.filter(pl.col("code").is_in(fetched))
        assert updated_rows["added_at"].to_list() == [today, today]

    def test_preserves_other_codes(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """fetched_codes に含まれないコードの added_at は変更なし。"""
        _seed_universe(manager, sample_universe)
        fetched = {"7203"}
        today = datetime.date.today().isoformat()
        stocks = pl.DataFrame({"code": list(fetched)})
        result = manager._update_existing(sample_universe, fetched, today, stocks)
        other = result.filter(pl.col("code") == "6758")
        assert other["added_at"][0] == "2024-01-03"

    def test_updates_source_from_stocks(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """stocks に source 列がある場合、fetched_codes の source が更新される。"""
        _seed_universe(manager, sample_universe)
        fetched = {"7203"}
        today = datetime.date.today().isoformat()
        stocks = pl.DataFrame({"code": ["7203"], "source": ["low"]})
        result = manager._update_existing(sample_universe, fetched, today, stocks)
        updated = result.filter(pl.col("code") == "7203")
        assert updated["source"][0] == "low"

    def test_no_source_column(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """stocks に source 列が無くても added_at のみ更新される。"""
        _seed_universe(manager, sample_universe)
        fetched = {"7203"}
        today = datetime.date.today().isoformat()
        stocks = pl.DataFrame({"code": ["7203"]})
        result = manager._update_existing(sample_universe, fetched, today, stocks)
        updated = result.filter(pl.col("code") == "7203")
        assert updated["source"][0] == "high"  # 変更なし


# ---------------------------------------------------------------------------
# _add_new_codes
# ---------------------------------------------------------------------------

class TestAddNewCodes:
    def test_adds_new_codes(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """未登録コードが追加される。"""
        _seed_universe(manager, sample_universe)
        stocks = pl.DataFrame({
            "code": ["8306", "9433"],
            "name": ["三菱UFJ", "KDDI"],
            "sector": ["銀行", "情報・通信"],
            "source": ["high", "low"],
        })
        existing = {"7203", "9984", "6758"}
        fetched = {"7203", "8306", "9433"}
        today_str = datetime.date.today().isoformat()
        today = datetime.date.today()
        count = manager._add_new_codes(stocks, existing, fetched, today_str, today)
        assert count == 2
        loaded = manager.load()
        assert set(loaded["code"].to_list()) == {"7203", "9984", "6758", "8306", "9433"}

    def test_no_new_codes(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """全コード既存 → 追加0。"""
        _seed_universe(manager, sample_universe)
        stocks = pl.DataFrame({
            "code": ["7203", "9984"],
            "name": ["トヨタ", "ソフトバンク"],
            "sector": ["輸送用機器", "情報・通信"],
        })
        existing = {"7203", "9984", "6758"}
        fetched = {"7203", "9984"}
        today_str = datetime.date.today().isoformat()
        today = datetime.date.today()
        count = manager._add_new_codes(stocks, existing, fetched, today_str, today)
        assert count == 0

    def test_fundamentals_fn_called(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """fundamentals_fn が各新規コードに対して呼ばれる。"""
        _seed_universe(manager, sample_universe)
        stocks = pl.DataFrame({
            "code": ["8306"],
            "name": ["三菱UFJ"],
            "sector": ["銀行"],
            "source": ["high"],
        })
        existing = {"7203", "9984", "6758"}
        fetched = {"8306"}
        today_str = datetime.date.today().isoformat()
        today = datetime.date.today()

        calls: list[str] = []

        def fund_fn(code: str, row, t: datetime.date) -> pl.DataFrame | None:
            calls.append(code)
            return pl.DataFrame([{"symbol": code, "sector": "test"}])

        manager._add_new_codes(stocks, existing, fetched, today_str, today, fundamentals_fn=fund_fn)
        assert calls == ["8306"]


# ---------------------------------------------------------------------------
# trim_to_max
# ---------------------------------------------------------------------------

class TestTrimToMax:
    def test_under_limit(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """max_size 以上 → 削除0。"""
        result = manager.trim_to_max(sample_universe, max_size=10)
        assert result == 0

    def test_exact_limit(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """max_size == len → 削除0。"""
        result = manager.trim_to_max(sample_universe, max_size=3)
        assert result == 0

    def test_over_limit(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """max_size 超過 → 古い added_at から削除。"""
        _seed_universe(manager, sample_universe)
        result = manager.trim_to_max(sample_universe, max_size=2)
        assert result == 1
        loaded = manager.load()
        codes = loaded.sort("added_at")["code"].to_list()
        # added_at 昇順で 7203(01-01), 9984(01-02) → 6758(01-03) が残る
        assert "6758" in codes
        assert len(loaded) == 2

    def test_max_size_zero(self, manager: UniverseManager, sample_universe: pl.DataFrame) -> None:
        """max_size=0 → 全削除。"""
        _seed_universe(manager, sample_universe)
        result = manager.trim_to_max(sample_universe, max_size=0)
        assert result == 3
        loaded = manager.load()
        assert len(loaded) == 0
