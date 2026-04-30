"""CLI ヘルパー関数。"""
from __future__ import annotations

import datetime
import logging

logger = logging.getLogger(__name__)


def _today_str() -> str:
    """今日の日付文字列（YYYY-MM-DD）。"""
    return datetime.date.today().isoformat()


def _kabutan_mode_to_strategy(mode: str) -> str:
    """kabutan-mode からデフォルト戦略名を決定。

    Args:
        mode: "high" / "low" / "all"

    Returns:
        戦略名
    """
    mapping = {"high": "new_high", "low": "new_low", "all": "new_high"}
    return mapping.get(mode, "new_high")


def _kabutan_mode_label(mode: str) -> str:
    """kabutan-mode の表示名。"""
    labels = {"high": "52週高値", "low": "52週安値", "all": "52週高値+安値"}
    return labels.get(mode, "52週高値")


def _market_to_universe_path(market: str) -> str:
    """market → universe.csv パス.

    Args:
        market: "us" or "jp"

    Returns:
        universe.csv のパス
    """
    if market == "us":
        return "config/universe_us.csv"
    return "config/universe.csv"


def _market_to_symbol_suffix(market: str) -> str:
    """market → yfinance symbol suffix.

    Args:
        market: "us" or "jp"

    Returns:
        suffix（jp: ".T", us: ""）
    """
    return ".T" if market == "jp" else ""


def _market_to_index_symbol(market: str) -> str:
    """market → 代表指数symbol.

    Args:
        market: "us" or "jp"

    Returns:
        指数symbol（jp: "^N225", us: "^GSPC"）
    """
    return "^N225" if market == "jp" else "^GSPC"
