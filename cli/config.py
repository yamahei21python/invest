"""CLI 設定読込ユーティリティ。"""
from __future__ import annotations

import logging
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)


def load_global_config() -> dict:
    """settings.yaml を読込。

    Returns:
        全体設定 dict
    """
    config_path = Path("config/settings.yaml")
    if not config_path.exists():
        raise FileNotFoundError(f"Global config not found: {config_path}")
    return yaml.safe_load(config_path.read_text()) or {}


def load_strategy_config(strategy_name: str) -> tuple[str, dict]:
    """戦略YAMLを読込。

    Args:
        strategy_name: 戦略名（例: "new_high"）

    Returns:
        (strategy_name, config_dict)

    Raises:
        FileNotFoundError: YAMLファイルが存在しない場合
    """
    yaml_path = Path(f"config/strategies/{strategy_name}.yaml")
    if not yaml_path.exists():
        raise FileNotFoundError(
            f"Strategy config not found: {yaml_path}. "
            f"Available: {list(Path('config/strategies').glob('*.yaml'))}"
        )
    config = yaml.safe_load(yaml_path.read_text()) or {}
    return strategy_name, config


def parse_range(range_str: str, step: float | None) -> list[float]:
    """CLIの範囲指定をパース。

    Args:
        range_str: "1.0-3.0" 形式
        step: ステップ（省略時は (end-start)/10）

    Returns:
        float値のリスト
    """
    parts = range_str.split("-")
    if len(parts) != 2:
        raise ValueError(
            f"Invalid range format: {range_str}. Use 'start-end' (e.g. 1.0-3.0)"
        )
    start, end = float(parts[0]), float(parts[1])
    if step is None:
        step = (end - start) / 10.0
    if step <= 0:
        return [start]
    count = int((end - start) / step) + 1
    return [float(f"{start + i * step:.6g}") for i in range(count)]
