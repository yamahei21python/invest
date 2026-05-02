"""新高値ブレイクアウト戦略（JP/US 共通）

ロジックは完全同一。差分（market_cap_min, index, max_vix 等）はYAMLで吸収。
"""
from __future__ import annotations

import datetime

import polars as pl

from core.config import StrategyConfig
from core.exit_rules import (
    EarningsRule,
    ExitContext,
    ExitRule,
    StopLossRule,
    TakeProfitRule,
    TimeStopRule,
    TrailingStopRule,
    run_exit_rules,
)
from core.interfaces import Strategy
from core.models import (
    Direction,
    ExitReason,
    ExitSignal,
    MarketCondition,
    Position,
)
from core.registry import register


class _NewHighStrategyBase(Strategy):
    """新高値ブレイクアウト戦略の共通ベースクラス."""

    def __init__(self, config: dict) -> None:
        self.config = config
        self.cfg = StrategyConfig.from_dict(config)
        self.exit_rules: list[ExitRule] = [
            StopLossRule(self.cfg.exit),
            TakeProfitRule(self.cfg.exit),
            TrailingStopRule(self.cfg.exit),
            EarningsRule(self.cfg.exit),
            TimeStopRule(self.cfg.exit),
        ]

    def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
        """エントリーシグナル生成（ベクター演算）"""
        vol = pl.col("Volume").fill_null(0)
        vol_ma = pl.col("vol_ma20").fill_null(0.0) * self.cfg.entry.volume_multiplier
        high_252 = pl.col("high_252").fill_null(1.0)

        cond_new_high = pl.col("is_new_high").fill_null(False) & (high_252 > 0.0)
        cond_volume = (vol > vol_ma) & (vol > 0)
        cond_bullish = (
            pl.when(self.cfg.entry.require_bullish)
            .then(pl.col("Close") - pl.col("Open"))
            .otherwise(pl.lit(1.0))
            > 0
        )
        cond_breakout_dist = (
            ((pl.col("Close") - high_252).fill_null(0.0) / high_252 * 100.0).abs()
            <= self.cfg.entry.max_distance_from_breakout_pct
        )
        # price_change_min_pct: 当日値動き（前日Close比）
        # 前日データなし(null)はスキップ（条件通過扱い）
        prev_close = pl.col("Close").shift(1).over("symbol")
        cond_price_change = prev_close.is_null() | (
            (pl.col("Close") - prev_close) / prev_close
            >= self.cfg.entry.price_change_min_pct / 100.0
        )
        cond_market_cap = (
            pl.col("market_cap").fill_null(999_999_999_999)
            >= self.cfg.screener.market_cap_min
        )
        cond_earnings = (
            pl.col("next_earnings_date").is_null()
            | (
                pl.col("next_earnings_date")
                .fill_null(datetime.date(2099, 1, 1))
                .sub(pl.col("Date"))
                .dt.total_days()
                >= self.cfg.entry.earnings_buffer_days
            )
        )

        return df.with_columns(
            pl.when(
                cond_new_high & cond_volume & cond_bullish & cond_price_change
                & cond_breakout_dist & cond_market_cap & cond_earnings
            )
            .then(True)
            .otherwise(False)
            .alias("signal"),
        ).select(["Date", "symbol", "signal"])

    def check_exits(
        self,
        positions: list[Position],
        market_data: dict[str, pl.DataFrame],
    ) -> list[ExitSignal]:
        """保有ポジションのエグジット条件チェック"""
        exits: list[ExitSignal] = []

        for pos in positions:
            symbol = pos.symbol
            if symbol not in market_data:
                continue

            df = market_data[symbol]
            if df.is_empty():
                continue

            # Date降順ソートで最新日を先頭に保証
            df = df.sort("Date", descending=True)
            today = df.row(0, named=True)
            context = ExitContext(
                open=today["Open"],
                high=today["High"],
                low=today["Low"],
                close=today["Close"],
                date=today["Date"],
                earnings_buffer_days=self.cfg.entry.earnings_buffer_days,
            )

            signal = run_exit_rules(self.exit_rules, pos, context)
            if signal is not None:
                exits.append(signal)

        return exits

    def should_trade(self, market_data: pl.DataFrame) -> MarketCondition:
        """市場環境判定"""
        if market_data.is_empty():
            return MarketCondition.RED

        row = market_data.row(0, named=True)

        # ボラティリティチェック
        if self.cfg.market_filter.volatility_source == "vi":
            vix = row.get("VI_Close")
            if vix is None or vix == 0.0:
                vix = row.get("HV20")
            if vix is not None and vix >= self.cfg.market_filter.max_vix:
                return MarketCondition.RED
        else:
            hv = row.get("HV20")
            if hv is not None and hv >= self.cfg.market_filter.hv_threshold:
                return MarketCondition.RED

        # トレンドチェック（200日MA以上）
        close: float = row["Close"]
        if self.cfg.market_filter.trend_ma_period and market_data.height > self.cfg.market_filter.trend_ma_period:
            ma = market_data["Close"].tail(self.cfg.market_filter.trend_ma_period).mean()
            if close < ma:
                return MarketCondition.RED

        return MarketCondition.GREEN

    def calculate_size(
        self, capital: float, entry_price: float, stop_loss: float,
    ) -> int:
        """ポジションサイズ計算（2%リスクルール優先）"""
        if capital <= 0 or entry_price <= 0 or entry_price == stop_loss:
            return 0

        risk_per_share = abs(entry_price - stop_loss)
        if risk_per_share <= 0:
            return 0

        # 2%リスクルール
        risk_amount = capital * (self.cfg.risk.max_portfolio_risk_pct / 100.0)
        qty_from_risk = max(0, int(risk_amount / risk_per_share))

        # 最大ポジションサイズ制限
        max_qty = int(capital * (self.cfg.risk.max_position_pct / 100.0) / entry_price)
        min_value = capital * (self.cfg.risk.min_position_pct / 100.0)
        min_qty = int(min_value / entry_price) if min_value > 0 else 0

        qty = min(qty_from_risk, max_qty)
        if qty < min_qty:
            return 0
        return qty


@register("new_high")
class NewHighStrategy(_NewHighStrategyBase):
    """日本株新高値ブレイクアウト戦略（@register name: "new_high"）"""


@register("us_new_high")
class USNewHighStrategy(_NewHighStrategyBase):
    """米国株新高値ブレイクアウト戦略（@register name: "us_new_high"）

    ロジックは new_high と同一。差分は YAML (market_filter 等) のみ。
    """


