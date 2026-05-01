"""CLI用データ準備ユーティリティ。

cmd_daily / cmd_backtest の共通ロジックを純粋関数として抽出。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

logger = logging.getLogger(__name__)


@dataclass
class StrategyContext:
    """戦略実行の共通コンテキスト。

    Attributes:
        strategy_name: 戦略名。
        strategy_config: 戦略設定dict。
        strategy: 戦略インスタンス。
        global_config: 全体設定dict。
        store_dir: DataStore パス。
        market: "jp" / "us"。
        suffix: yfinance symbol suffix。
        universe: sourceフィルタ済みのuniverse DataFrame。
        symbols: yfinance symbol リスト。
        codes: 銘柄コードリスト。
        name_map: code → name のdict。
    """

    strategy_name: str
    strategy_config: dict
    strategy: Any
    global_config: dict
    store_dir: str
    market: str
    suffix: str
    universe: pl.DataFrame
    symbols: list[str]
    codes: list[str]
    name_map: dict[str, str]


def filter_universe_by_source(
    universe: pl.DataFrame, strategy_name: str, kabutan_mode: str,
) -> pl.DataFrame:
    """universeをsource列でフィルタ。空の場合は空DataFrameを返す。

    Args:
        universe: universe.csvから読み込んだDataFrame。
        strategy_name: 戦略名 (``"new_high"`` or ``"new_low"``)。
        kabutan_mode: kabutanモード (``"high"``, ``"low"``, ``"all"``)。

    Returns:
        フィルタ済みDataFrame。source列不在または ``kabutan_mode="all"`` の
        場合は入力をそのまま返す。該当銘柄なし時は空DataFrame。
    """
    if "source" not in universe.columns or kabutan_mode == "all":
        return universe
    source_filter = "high" if strategy_name == "new_high" else "low"
    return universe.filter(pl.col("source").is_in([source_filter, "all"]))


def join_ohlcv_with_fundamentals(
    df_ohlcv: pl.DataFrame, codes: list[str], store: Any,
    suffix: str = ".T",
) -> pl.DataFrame:
    """OHLCVにcode列追加 + fundamentalsをleft join。fundamentals空時はダミー値。

    Args:
        df_ohlcv: OHLCVデータ。 ``symbol`` 列 (``"7203.T"`` 形式) を含む。
        codes: fundamentals取得対象のコードリスト。
        store: DataStoreインスタンス。
        suffix: symbol から除去するsuffix（market="us" 時は ""）。

    Returns:
        ``code``, ``market_cap``, ``next_earnings_date``, ``sector`` 列が
        追加されたDataFrame。fundamentals空時はダミー値
        (``market_cap=1T``, ``sector="不明"``) で埋める。
    """
    df = df_ohlcv.with_columns(
        pl.col("symbol").str.replace(rf"\{suffix}$", "").alias("code")
    )
    df_fund = store.get_fundamentals_batch(codes)
    if not df_fund.is_empty():
        df_fund_renamed = df_fund.rename({"symbol": "code"})
        return df.join(df_fund_renamed, on="code", how="left")
    return df.with_columns(
        [
            pl.lit(1_000_000_000_000.0).alias("market_cap"),
            pl.lit(None).cast(pl.Date).alias("next_earnings_date"),
            pl.lit("不明").alias("sector"),
        ]
    )


def split_per_symbol(df: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """DataFrameをsymbol単位のdictに分割。

    Args:
        df: ``symbol`` 列, ``Date`` 列を含むDataFrame。

    Returns:
        symbolをキー、Dateでソート済みDataFrameを値とするdict。
    """
    data: dict[str, pl.DataFrame] = {}
    for sym in df["symbol"].unique().to_list():
        data[sym] = df.filter(pl.col("symbol") == sym).sort("Date")
    return data


def prepare_daily_data(
    store: Any,
    symbols: list[str],
    codes: list[str],
    start: str,
    end: str,
    suffix: str = ".T",
) -> pl.DataFrame:
    """daily用: OHLCV一括取得 → code列追加 → fundamentals join。

    Args:
        store: DataStoreインスタンス。
        symbols: yfinanceシンボルリスト (``"7203.T"`` 形式)。
        codes: fundamentals取得対象のコードリスト。
        start: データ開始日 (ISO形式)。
        end: データ終了日 (ISO形式)。
        suffix: symbol から除去するsuffix（market="us" 時は ""）。

    Returns:
        準備済みDataFrame。OHLCV空時は空DataFrameを返す。
    """
    df_ohlcv = store.get_ohlcv_batch("yahoo", symbols, start, end)
    if df_ohlcv.is_empty():
        return df_ohlcv
    return join_ohlcv_with_fundamentals(df_ohlcv, codes, store, suffix=suffix)
