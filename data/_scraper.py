"""data/_scraper — スクレイパー共通ユーティリティ。

KabutanScraper / FinvizScraper の get_stocks() に共通する
high/low/all ディスパッチ + source判定ロジックを集約。
"""
from __future__ import annotations

import polars as pl


def merge_high_low_stocks(
    high: pl.DataFrame,
    low: pl.DataFrame,
) -> pl.DataFrame:
    """high/low 両方のDataFrameをマージ。重複は high 優先。

    Args:
        high: 高値更新銘柄DataFrame（空可）。
        low: 安値更新銘柄DataFrame（空可）。

    Returns:
        source列付きのマージ済みDataFrame。
    """
    if high.is_empty():
        df = low
    elif low.is_empty():
        df = high
    else:
        df = pl.concat([high, low]).unique(subset=["code"], keep="first")

    if df.is_empty():
        return df

    high_codes = set(high["code"].to_list()) if not high.is_empty() else set()
    return df.with_columns(
        pl.when(pl.col("code").is_in(high_codes))
        .then(pl.lit("high"))
        .otherwise(pl.lit("low"))
        .alias("source")
    )
