"""グローバルテストフィクスチャ"""
from __future__ import annotations

import datetime
from pathlib import Path
from unittest.mock import MagicMock

import polars as pl
import pytest
import yaml

from tests.mock_data import (
    SYMBOL_SPECS,
    build_mock_funda,
    build_mock_insufficient_data,
    build_mock_market_data,
    build_mock_ohlcv,
    join_funda,
)


@pytest.fixture(scope="session")
def mock_bt_data() -> dict[str, pl.DataFrame]:
    """全5symbolのモックOHLCV（全テスト共通）"""
    return build_mock_ohlcv()


@pytest.fixture(scope="session")
def mock_funda() -> pl.DataFrame:
    """Fundamentalsモック"""
    return build_mock_funda()


@pytest.fixture(scope="session")
def mock_market_data() -> pl.DataFrame:
    """日経平均モック"""
    return build_mock_market_data()


@pytest.fixture(scope="session")
def mock_bt_data_with_funda(mock_bt_data, mock_funda) -> dict[str, pl.DataFrame]:
    """fundamentals列join済みのOHLCV (engine.run() 直渡し用)"""
    return join_funda(mock_bt_data, mock_funda)


@pytest.fixture(scope="function")
def mock_strategy():
    """汎用モックStrategy"""
    s = MagicMock()
    s.name = "new_high"
    s.config = {
        "entry": {"execution": "next_open"},
        "exit": {"stop_loss_pct": 8.0, "take_profit_pct": 20.0},
        "risk": {"max_position_pct": 20.0},
    }

    def gen_signals(df):
        return df.select(
            pl.col("Date"), pl.col("symbol"),
            (pl.col("Close") > pl.col("high_252").fill_null(0)).alias("signal"),
        )
    s.generate_signals.side_effect = gen_signals
    return s


@pytest.fixture(scope="function")
def mock_pipeline():
    """汎用モックPipeline (rolling_max=3の簡易版)"""
    p = MagicMock()

    def add_features(df):
        return df.with_columns([
            pl.col("Close").rolling_max(3).shift(1).over("symbol").alias("high_252"),
            pl.col("Volume").rolling_mean(2).shift(1).over("symbol").alias("vol_ma20"),
            (pl.col("Close") > pl.col("Close").rolling_max(3).shift(1).over("symbol"))
            .fill_null(False).alias("is_new_high"),
        ])
    p.add_features.side_effect = add_features
    return p


@pytest.fixture(scope="function")
def bt_config():
    """バックテスト設定"""
    return {
        "backtest": {
            "initial_capital": 1_000_000,
            "commission_pct": 0.001,
            "slippage_pct": 0.0005,
        },
    }


@pytest.fixture(scope="session")
def strat_config() -> dict:
    """new_high戦略YAML設定 (実ファイル読込)。テスト用に price_change_min_pct=0 で override."""
    cfg = yaml.safe_load(Path("config/strategies/new_high.yaml").read_text())
    # テストデータが緩やかな上昇なので3%フィルターは無効化
    cfg.setdefault("entry", {})["price_change_min_pct"] = 0.0
    return cfg


@pytest.fixture(scope="function")
def symbol_names() -> list[str]:
    return list(SYMBOL_SPECS.keys())
