"""data/pipeline.py — データ加工パイプライン（指標計算）"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import polars as pl

if TYPE_CHECKING:
    from data.vi import NikkeiVIFetcher


class DataPipeline:
    """データ加工パイプライン — 指標計算を一元管理。

    各 DataSource が取得した生 OHLCV データに対して、
    high_252 / vol_ma20 / HV20 等の指標を付加する。
    ルックアヘッドバイアス防止（shift(1)）もここで担保。
    """

    def __init__(self, vi_fetcher: NikkeiVIFetcher | None = None) -> None:
        """初期化。

        Args:
            vi_fetcher: NikkeiVIFetcher インスタンス（省略時は VI 結合なし）
        """
        self.vi_fetcher = vi_fetcher

    def add_features(self, df: pl.DataFrame) -> pl.DataFrame:
        """個別銘柄データに指標列を追加。

        追加カラム:
          - high_252: Close.rolling_max(252).shift(1) — 当日を含めない
          - vol_ma20: Volume.rolling_mean(20).shift(1) — 当日を含めない
          - is_new_high: Close > high_252（null時はFalse）

        Args:
            df: Date, symbol, Open, High, Low, Close, Volume 列を含む DataFrame

        Returns:
            指標列が追加された DataFrame（行数 unchanged）
        """
        return df.with_columns([
            pl.col("Close").rolling_max(window_size=252).over("symbol").shift(1).alias("high_252"),
            pl.col("Volume").rolling_mean(window_size=20).over("symbol").shift(1).alias("vol_ma20"),
            (pl.col("Close") > pl.col("Close").rolling_max(window_size=252).over("symbol").shift(1))
            .fill_null(False)
            .alias("is_new_high"),
        ])

    def get_market_data(
        self, n225_df: pl.DataFrame, start: str, end: str,
    ) -> pl.DataFrame:
        """市場環境判定用データを構築。

        日経平均 + 日経VI（またはHV）を結合した DataFrame を返す。
        should_trade() に直接渡せる。

        Args:
            n225_df: 日経平均 OHLCV データ（Date, Close 列必須）
            start, end: 指定期間（YYYY-MM-DD）

        Returns:
            Date, Close, VI_Close, HV20 列の DataFrame
        """
        hv20_df = self._calc_hv20(n225_df)
        vi_df = self._load_vi(start, end)
        return self._join_and_filter(hv20_df, vi_df, start, end)

    def _calc_hv20(self, n225_df: pl.DataFrame) -> pl.DataFrame:
        """日経平均の HV20 を計算。

        daily_returns.rolling_std(20) * sqrt(252) * 100

        Args:
            n225_df: 日経平均 OHLCV データ（Date, Close 列必須）

        Returns:
            Date, Close, HV20 列の DataFrame（Date 昇順）
        """
        base = n225_df.sort("Date")
        return (
            base.with_columns(
                (pl.col("Close").pct_change())
                .rolling_std(window_size=20)
                .mul(math.sqrt(252) * 100)
                .alias("HV20")
            )
            .select("Date", "Close", "HV20")
        )

    def _load_vi(self, start: str, end: str) -> pl.DataFrame:
        """日経VI データを取得。

        vi_fetcher が未設定 / 取得失敗 / データ空 のいずれかの場合、
        空の DataFrame を返す（呼出側で null 補完）。

        Args:
            start, end: 指定期間（YYYY-MM-DD）

        Returns:
            Date, VI_Close 列の DataFrame。取得失敗時は空。
        """
        if self.vi_fetcher is None:
            return pl.DataFrame(schema={"Date": pl.Date, "VI_Close": pl.Float64})

        try:
            vi_df = self.vi_fetcher.get_vi_for_period(start, end)
            if vi_df.is_empty():
                return pl.DataFrame(schema={"Date": pl.Date, "VI_Close": pl.Float64})
            vi_daily = self.vi_fetcher.get_daily_vi()
            if vi_daily.is_empty():
                return pl.DataFrame(schema={"Date": pl.Date, "VI_Close": pl.Float64})
            return vi_daily.select("Date", "Close").rename({"Close": "VI_Close"})
        except Exception:
            return pl.DataFrame(schema={"Date": pl.Date, "VI_Close": pl.Float64})

    def _join_and_filter(
        self,
        hv20_df: pl.DataFrame,
        vi_df: pl.DataFrame,
        start: str,
        end: str,
    ) -> pl.DataFrame:
        """HV20 と VI を結合し、指定期間でフィルタ。

        vi_df が空の場合は VI_Close 列に null を補完。

        Args:
            hv20_df: _calc_hv20 の出力（Date, Close, HV20）
            vi_df: _load_vi の出力（Date, VI_Close）。空可。
            start, end: 指定期間（YYYY-MM-DD）

        Returns:
            Date, Close, VI_Close, HV20 列の DataFrame（指定期間・Date 昇順）
        """
        import datetime

        start_dt = datetime.date.fromisoformat(start)
        end_dt = datetime.date.fromisoformat(end)

        if vi_df.is_empty():
            hv20_df = hv20_df.with_columns(
                pl.lit(None).cast(pl.Float64).alias("VI_Close")
            )
        else:
            hv20_df = hv20_df.join_asof(vi_df, on="Date", strategy="backward")

        return hv20_df.filter(
            (pl.col("Date") >= start_dt) & (pl.col("Date") <= end_dt)
        ).sort("Date")
