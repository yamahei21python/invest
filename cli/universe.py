"""universe.csv 管理・fundamentals 初期化 — CLI表示層。"""
from __future__ import annotations

import datetime
import logging
from pathlib import Path
from typing import Any

import polars as pl

from cli.helpers import _kabutan_mode_label, _market_to_universe_path, _today_str
from data.universe import UniverseManager

logger = logging.getLogger(__name__)


def _resolve_universe_path(config: dict, market: str = "jp") -> str:
    """universe.csv のパス解決。

    Args:
        config: settings.yaml の global_config dict
        market: "jp" / "us"

    Returns:
        universe.csv のパス
    """
    if market == "us":
        return "config/universe_us.csv"
    return (
        config.get("global", {}).get("universe_path")
        or config.get("backtest", {}).get("universe")
        or "config/universe.csv"
    )


def _ensure_existing_fundamentals(store: Any, universe_path: str) -> None:
    """既存29銘柄の fundamentals.parquet を初回のみ初期化。

    Args:
        store: DataStore インスタンス
        universe_path: universe.csv のパス（code, sector 読込用）

    Notes:
        - 既に fundamentals.parquet が存在する場合は何もしない
        - market_cap はダミー値 1兆円（generate_signals の fill_null 回避用）
        - next_earnings_date は null（フィルタ実質無効）
    """
    if store.has_fundamentals():
        return
    if not Path(universe_path).exists():
        logger.warning("[init] WARNING: %s not found. Skipping fundamentals init.", universe_path)
        return

    universe = pl.read_csv(
        universe_path,
        schema_overrides={
            "code": pl.String, "name": pl.String, "sector": pl.String,
            "source": pl.String, "added_at": pl.String,
        },
    )
    if universe.is_empty():
        return

    today = datetime.date.today()
    records = [
        {
            "symbol": str(row["code"]),
            "sector": row["sector"],
            "market_cap": 1_000_000_000_000.0,
            "next_earnings_date": None,
            "fetched_at": today,
        }
        for row in universe.iter_rows(named=True)
    ]
    df = pl.DataFrame(records)
    store.save_fundamentals(df)
    logger.info("[init] fundamentals.parquet initialized: %s records", len(records))


def _update_universe(
    store: Any, config: dict[str, Any], mode: str = "high", market: str = "jp"
) -> None:
    """kabutan/finvizリストから universe.csv を更新。

    Args:
        store: DataStore インスタンス
        config: settings.yaml の global_config dict
        mode: "high" / "low" / "all"
        market: "jp" / "us"
    """
    if market == "us":
        universe_path = _market_to_universe_path("us")
    else:
        universe_path = (
            config.get("global", {}).get("universe_path")
            or config.get("backtest", {}).get("universe")
            or _market_to_universe_path("jp")
        )
    manager = UniverseManager(store, config, universe_path=universe_path)
    result = manager.update_from_source(mode, market)

    if not result:
        logger.info("  %s銘柄なし、または取得失敗 → スキップ", _kabutan_mode_label(mode))
        return

    logger.info(
        "  %s: %s更新 / %s追加 / %s削除",
        universe_path, result.updated, result.added, result.removed,
    )


# 後方互換エイリアス
_update_universe_from_kabutan = _update_universe
