"""core/registry — 戦略プラグインのレジストリ"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.interfaces import Strategy

_strategies: dict[str, type[Strategy]] = {}


def register(name: str):
    """デコレータ: 戦略クラスをレジストリに登録

    Args:
        name: 戦略の識別名（例: "new_high"）

    Returns:
        デコレータ関数。登録されたクラスをそのまま返す。

    Example:
        @register("new_high")
        class NewHighStrategy(Strategy):
            ...
    """

    def wrapper(cls: type[Strategy]) -> type[Strategy]:
        _strategies[name] = cls
        return cls

    return wrapper


def get_strategy(name: str, config: dict) -> Strategy:
    """名前から戦略インスタンスを生成

    Args:
        name: 登録済み戦略名
        config: 戦略設定辞書（__init__に渡される）

    Returns:
        Strategy: 戦略インスタンス

    Raises:
        ValueError: 未登録の戦略名が指定された場合
    """
    if name not in _strategies:
        available = ", ".join(list_strategies()) or "(none)"
        raise ValueError(f"Unknown strategy: {name}. Available: {available}")
    return _strategies[name](config)


def list_strategies() -> list[str]:
    """登録済み戦略名一覧（ソート済み）

    Returns:
        登録済み戦略名のリスト（アルファベット順）
    """
    return sorted(_strategies.keys())
