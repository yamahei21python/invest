"""core/config — 戦略設定 dataclass 群.

YAML dict を型付き dataclass に変換し、戦略クラスでの config 羅列を削減する。
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields


def _pick(d: dict, key: str, default: object) -> object:
    """dict から指定キーを取得。キー不在時は default 返却。

    Args:
        d: 入力 dict。
        key: 取得キー。
        default: キー不在時のデフォルト値。

    Returns:
        d[key] または default。
    """
    return d[key] if key in d else default


@dataclass
class ScreenerConfig:
    """スクリーナー設定。"""

    high_period_days: int = 252
    market_cap_min: float = 1_000_000_000
    volume_avg_period: int = 20
    volume_multiplier: float = 1.5

    @classmethod
    def from_dict(cls, d: dict) -> ScreenerConfig:
        """dict から ScreenerConfig 生成。

        Args:
            d: スクリーナー設定 dict。

        Returns:
            ScreenerConfig インスタンス。
        """
        return cls(
            high_period_days=_pick(d, "high_period_days", 252),
            market_cap_min=_pick(d, "market_cap_min", 1_000_000_000),
            volume_avg_period=_pick(d, "volume_avg_period", 20),
            volume_multiplier=_pick(d, "volume_multiplier", 1.5),
        )


@dataclass
class EntryConfig:
    """エントリー設定。"""

    price_change_min_pct: float = 3.0
    volume_multiplier: float = 2.0
    require_bullish: bool = True
    max_upper_shadow_ratio: float = 0.5
    max_distance_from_breakout_pct: float = 5.0
    execution: str = "next_open"
    earnings_buffer_days: int = 7

    @classmethod
    def from_dict(cls, d: dict) -> EntryConfig:
        """dict から EntryConfig 生成。

        Args:
            d: エントリー設定 dict。

        Returns:
            EntryConfig インスタンス。
        """
        return cls(
            price_change_min_pct=_pick(d, "price_change_min_pct", 3.0),
            volume_multiplier=_pick(d, "volume_multiplier", 2.0),
            require_bullish=_pick(d, "require_bullish", True),
            max_upper_shadow_ratio=_pick(d, "max_upper_shadow_ratio", 0.5),
            max_distance_from_breakout_pct=_pick(d, "max_distance_from_breakout_pct", 5.0),
            execution=_pick(d, "execution", "next_open"),
            earnings_buffer_days=_pick(d, "earnings_buffer_days", 7),
        )


@dataclass
class ExitConfig:
    """エグジット設定。"""

    stop_loss_pct: float = 8.0
    take_profit_pct: float = 20.0
    take_profit_action: str = "half"
    trailing_stop_range: list[float] = field(default_factory=lambda: [5.0, 10.0])
    time_stop_bdays: int = 42
    time_stop_days: int = 60
    time_stop_min_gain_pct: float = 10.0
    stop_limit_decline_pct: float = 7.0

    @classmethod
    def from_dict(cls, d: dict) -> ExitConfig:
        """dict から ExitConfig 生成。

        Args:
            d: エグジット設定 dict。

        Returns:
            ExitConfig インスタンス。
        """
        return cls(
            stop_loss_pct=_pick(d, "stop_loss_pct", 8.0),
            take_profit_pct=_pick(d, "take_profit_pct", 20.0),
            take_profit_action=_pick(d, "take_profit_action", "half"),
            trailing_stop_range=_pick(d, "trailing_stop_range", [5.0, 10.0]),
            time_stop_bdays=_pick(d, "time_stop_bdays", 42),
            time_stop_days=_pick(d, "time_stop_days", 60),
            time_stop_min_gain_pct=_pick(d, "time_stop_min_gain_pct", 10.0),
            stop_limit_decline_pct=_pick(d, "stop_limit_decline_pct", 7.0),
        )


@dataclass
class RiskConfig:
    """リスク管理設定。"""

    max_position_pct: float = 20.0
    min_position_pct: float = 10.0
    max_positions: int = 5
    max_sector_pct: float = 30.0
    max_portfolio_risk_pct: float = 2.0

    @classmethod
    def from_dict(cls, d: dict) -> RiskConfig:
        """dict から RiskConfig 生成。

        Args:
            d: リスク設定 dict。

        Returns:
            RiskConfig インスタンス。
        """
        return cls(
            max_position_pct=_pick(d, "max_position_pct", 20.0),
            min_position_pct=_pick(d, "min_position_pct", 10.0),
            max_positions=_pick(d, "max_positions", 5),
            max_sector_pct=_pick(d, "max_sector_pct", 30.0),
            max_portfolio_risk_pct=_pick(d, "max_portfolio_risk_pct", 2.0),
        )


@dataclass
class MarketFilterConfig:
    """市場環境フィルター設定。"""

    index: str = "^N225"
    trend_ma_period: int = 200
    max_decline_from_high_pct: float = 10.0
    volatility_source: str = "vi"
    max_vix: float = 25.0
    hv_period: int = 20
    hv_threshold: float = 25.0

    @classmethod
    def from_dict(cls, d: dict) -> MarketFilterConfig:
        """dict から MarketFilterConfig 生成。

        Args:
            d: 市場フィルター設定 dict。

        Returns:
            MarketFilterConfig インスタンス。
        """
        return cls(
            index=_pick(d, "index", "^N225"),
            trend_ma_period=_pick(d, "trend_ma_period", 200),
            max_decline_from_high_pct=_pick(d, "max_decline_from_high_pct", 10.0),
            volatility_source=_pick(d, "volatility_source", "vi"),
            max_vix=_pick(d, "max_vix", 25.0),
            hv_period=_pick(d, "hv_period", 20),
            hv_threshold=_pick(d, "hv_threshold", 25.0),
        )


@dataclass
class StrategyConfig:
    """戦略全体設定。

    YAML dict → 型付き dataclass。各サブ設定はデフォルト値を持つ。

    Attributes:
        screener: スクリーナー設定。
        entry: エントリー設定。
        exit: エグジット設定。
        risk: リスク管理設定。
        market_filter: 市場環境フィルター設定。
    """

    screener: ScreenerConfig = field(default_factory=ScreenerConfig)
    entry: EntryConfig = field(default_factory=EntryConfig)
    exit: ExitConfig = field(default_factory=ExitConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    market_filter: MarketFilterConfig = field(default_factory=MarketFilterConfig)

    @classmethod
    def from_dict(cls, d: dict) -> StrategyConfig:
        """dict から StrategyConfig 生成。

        Args:
            d: 戦略設定 dict。キー: screener, entry, exit, risk, market_filter。

        Returns:
            StrategyConfig インスタンス。
        """
        return cls(
            screener=ScreenerConfig.from_dict(d.get("screener", {})),
            entry=EntryConfig.from_dict(d.get("entry", {})),
            exit=ExitConfig.from_dict(d.get("exit", {})),
            risk=RiskConfig.from_dict(d.get("risk", {})),
            market_filter=MarketFilterConfig.from_dict(d.get("market_filter", {})),
        )

    def to_dict(self) -> dict:
        """dataclass を dict に変換。

        BacktestEngine 等の legacy .config.get() 参照との互換用。

        Returns:
            ネスト dict。
        """
        return {
            f.name: _dataclass_to_dict(getattr(self, f.name))
            for f in fields(self)
        }


def _dataclass_to_dict(obj: object) -> object:
    """dataclass を dict に再帰変換。

    Args:
        obj: dataclass インスタンス。

    Returns:
        dict またはプリミティブ値。
    """
    if hasattr(obj, "__dataclass_fields__"):
        return {f.name: _dataclass_to_dict(getattr(obj, f.name)) for f in fields(obj)}  # type: ignore[arg-type]
    return obj
