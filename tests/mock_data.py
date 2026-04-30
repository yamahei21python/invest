"""バックテスト検証用モックデータ生成

N_DAYS=300 → rolling_max(252) が行252から非null → 48 signal対象日
Volume制約 (multiplier=2.0): 定数spikeではmax 10日間しかpass不可
  → 10M spikeで信号=day252-261 (10日)  → 検証には十分

Symbol設計:
  A: 緩上昇 100→299 (t*1.0) → 連続信号
  B: 高値安定→日替わりspike→急落 → 1日のみ信号 + SL
  C: ボックス 500±50 → 信号ゼロ
  D: 急騰→急落 → 1日信号 + SL確実
  E: 上昇+決算日制限 → earnings filter検証
  F: 10日のみ (warmup不足) → 信号ゼロ  (test専用)
"""
from __future__ import annotations

import datetime
import math
from typing import Callable

import polars as pl

MOCK_START = datetime.date(2024, 1, 1)
N_DAYS = 320

# Volume定数
VOL_BASE = 100_000       # warmup期
VOL_SPIKE = 10_000_000    # 信号期 (100x)
VOL_SPIKE_START = 252     # 最初の信号日からspike


def _dates() -> list[datetime.date]:
    return [MOCK_START + datetime.timedelta(days=i) for i in range(N_DAYS)]


def _volume_step(i: int, base: int = VOL_BASE, spike: int = VOL_SPIKE, start: int = VOL_SPIKE_START) -> int:
    """step関数: start以降はspike値"""
    return spike if i >= start else base


def _close_fn_a(i: int) -> float:
    """A: 緩上昇 100→359, day262以降は+5/day加速 → TP(+20%)到達可能"""
    if i <= 261:
        return 100.0 + float(i)
    return 100.0 + 261.0 + float(i - 261) * 5.0


def _close_fn_b(i: int) -> float:
    """B: 高値安定 1000 → 日替わりspike(1045) → 急落 → SL発動"""
    if i < VOL_SPIKE_START:
        return 1000.0
    if i == VOL_SPIKE_START:
        return 1045.0  # +4.5% (distance≤5%通過)
    # 急落: 1045 → 935 (SL発動確認用。entry@1035, SL=952)
    decline = float(i - VOL_SPIKE_START)
    return max(935.0, 1045.0 - decline * 10.0)


def _volume_b(i: int) -> int:
    """B: 日替わりspikeのみ出来高急増"""
    if i == VOL_SPIKE_START:
        return 3_000_000  # 3x → multiplier=2.0通過
    return VOL_BASE


def _close_fn_c(i: int) -> float:
    """C: ボックス 500±50"""
    return 500.0 + math.sin(i * 0.05) * 50.0


def _close_fn_d(i: int) -> float:
    """D: 急騰→日替わりspike→急落 (SL用)"""
    if i < VOL_SPIKE_START:
        return 200.0 + float(i) * 0.1  # 200→225
    if i == VOL_SPIKE_START:
        return 235.0  # 新高値 (225→235, +4.4%→distance通過)
    if i == VOL_SPIKE_START + 1:
        # Entry日 (翌日寄付)。このCloseでSL発動するように
        return 200.0  # 急落
    # さらに下落
    return max(100.0, 200.0 - float(i - VOL_SPIKE_START - 1) * 30.0)


def _close_fn_e(i: int) -> float:
    """E: 上昇 200→399 + 決算日制限"""
    return 200.0 + float(i) * 0.5


def _volume_e(i: int) -> int:
    """E: Aと同じstep"""
    return _volume_step(i)


def _low_price(close: float, sym: str) -> float:
    """Low計算。Dは深い安値(SL発動用)"""
    if sym == "D":
        return max(0.1, close * 0.85)  # -15% → SL(-8%)確実突破
    return close - 1.5


def _fundamentals() -> pl.DataFrame:
    """Fundamentalsモック"""
    next_earnings = MOCK_START + datetime.timedelta(days=260)  # day260=決算日
    return pl.DataFrame({
        "symbol": ["A", "B", "C", "D", "E"],
        "sector": ["製造", "金融", "情報", "素材", "医薬"],
        "market_cap": [1_000_000_000_000] * 5,
        "next_earnings_date": [
            None,    # A: 無し
            None,    # B: 無し
            None,    # C: 無し
            None,    # D: 無し
            next_earnings,  # E: day260
        ],
        "fetched_at": [MOCK_START] * 5,
    })


# Symbol -> (close_fn, vol_fn, funda_index)
SYMBOL_SPECS: dict[str, tuple[Callable[[int], float] | None, Callable[[int], int] | None, int]] = {
    "A": (_close_fn_a, None, 0),
    "B": (_close_fn_b, _volume_b, 1),
    "C": (_close_fn_c, None, 2),
    "D": (_close_fn_d, None, 3),
    "E": (_close_fn_e, _volume_e, 4),
}


def build_mock_ohlcv(symbols: list[str] | None = None) -> dict[str, pl.DataFrame]:
    """モックOHLCVデータ生成

    Args:
        symbols: 生成対象symbol。None=全5symbol

    Returns:
        {symbol: OHLCV DataFrame} (Date, symbol, Open, High, Low, Close, Volume)
    """
    if symbols is None:
        symbols = list(SYMBOL_SPECS.keys())

    dates = _dates()

    def make_df(sym: str) -> pl.DataFrame:
        close_fn, vol_fn, _ = SYMBOL_SPECS[sym]
        close = [close_fn(i) for i in range(N_DAYS)]
        vol = [vol_fn(i) if vol_fn else _volume_step(i) for i in range(N_DAYS)]
        return pl.DataFrame({
            "Date": dates,
            "symbol": [sym] * N_DAYS,
            "Open": [max(0.01, c - 1.0) for c in close],  # 陽線 (Close > Open)
            "High": [c + 0.5 for c in close],
            "Low": [_low_price(c, sym) for c in close],
            "Close": close,
            "Volume": vol,
        })

    return {sym: make_df(sym) for sym in symbols}


def build_mock_funda(symbols: list[str] | None = None) -> pl.DataFrame:
    """Fundamentalsモック"""
    if symbols is None:
        symbols = list(SYMBOL_SPECS.keys())
    all_funda = _fundamentals()
    return all_funda.filter(pl.col("symbol").is_in(symbols))


def build_mock_market_data() -> pl.DataFrame:
    """日経平均モック (単調上昇)"""
    dates = _dates()
    return pl.DataFrame({
        "Date": dates,
        "Close": [30000.0 + i * 10 for i in range(N_DAYS)],
        "VI_Close": [15.0] * N_DAYS,  # 低ボラ → GREEN
        "HV20": [10.0] * N_DAYS,
    })


def build_mock_insufficient_data() -> dict[str, pl.DataFrame]:
    """F4用: 252日未満のデータ (10日分)"""
    dates = [MOCK_START + datetime.timedelta(days=i) for i in range(10)]
    df = pl.DataFrame({
        "Date": dates,
        "symbol": ["F"] * 10,
        "Open": [1000.0] * 10,
        "High": [1010.0] * 10,
        "Low": [990.0] * 10,
        "Close": [1000.0 + i * 2.0 for i in range(10)],
        "Volume": [1_000_000] * 10,
    })
    return {"F": df}


def join_funda(
    ohlcv: dict[str, pl.DataFrame],
    funda: pl.DataFrame,
) -> dict[str, pl.DataFrame]:
    """OHLCVにfundamentals列をjoin。

    generate_signals() が market_cap / next_earnings_date を参照するため、
    engine.run() 前に呼ぶ必要がある。

    Args:
        ohlcv: {symbol: OHLCV DataFrame}
        funda: fundamentals DataFrame (symbol, sector, market_cap, next_earnings_date)

    Returns:
        fundamentals列が追加された {symbol: DataFrame}
    """
    result: dict[str, pl.DataFrame] = {}
    for sym, df in ohlcv.items():
        f = funda.filter(pl.col("symbol") == sym)
        if f.is_empty():
            result[sym] = df.with_columns([
                pl.lit("不明").alias("sector"),
                pl.lit(0.0).alias("market_cap"),
                pl.lit(None).alias("next_earnings_date"),
            ])
            continue
        result[sym] = df.with_columns([
            pl.lit(f["sector"][0]).cast(pl.String).alias("sector"),
            pl.lit(f["market_cap"][0]).cast(pl.Float64).alias("market_cap"),
            pl.lit(f["next_earnings_date"][0]).alias("next_earnings_date"),
        ])
    return result
