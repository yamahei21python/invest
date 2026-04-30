"""core/models — 不変シグナル・可変ポジションのデータモデル定義"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from enum import Enum


class Direction(Enum):
    """ポジション方向"""

    LONG = "LONG"
    SHORT = "SHORT"


class SignalType(Enum):
    """シグナル種別（将来のUI表示用に予約）"""

    ENTRY = "ENTRY"
    EXIT = "EXIT"


class ExitReason(Enum):
    """エグジット理由"""

    STOP_LOSS = "SL"
    TAKE_PROFIT = "TP"
    TRAILING_STOP = "TS"
    TIME_STOP = "TIME"
    EARNINGS = "ER"  # 決算跨ぎ決済


class MarketCondition(Enum):
    """市場環境判定"""

    GREEN = "GREEN"  # エントリー許可
    RED = "RED"  # エントリー停止


@dataclass(frozen=True)
class Signal:
    """エントリーシグナル（不変）

    Attributes:
        symbol: 銘柄コード（例: "7203.T"）
        date: シグナル発生日
        direction: ポジション方向（LONG/SHORT）
        price: エントリー価格（終値基準）
        stop_loss: 損切り価格
    """

    symbol: str
    date: datetime.date
    direction: Direction
    price: float
    stop_loss: float


@dataclass(frozen=True)
class ExitSignal:
    """エグジットシグナル（不変）

    Attributes:
        symbol: 銘柄コード
        date: エグジット発生日
        reason: エグジット理由
        price: エグジット価格
        quantity: 決済数量（部分決済対応）
    """

    symbol: str
    date: datetime.date
    reason: ExitReason
    price: float
    quantity: int


@dataclass
class Position:
    """保有ポジション（可変）

    highest_price / lowest_price は entry_price で初期化。
    LONG: highest_price をトレーリング基準に使用。
    SHORT: lowest_price をトレーリング基準に使用。

    Attributes:
        symbol: 銘柄コード
        entry_date: エントリー日
        entry_price: エントリー価格
        quantity: 保有株数
        direction: ポジション方向
        stop_loss: 損切り価格
        highest_price: 最高値（entry_priceで初期化）
        lowest_price: 最低値（entry_priceで初期化）
        sector: セクター名
        strategy_name: 戦略名
        half_taken: 半分利確済みフラグ
        stop_loss_hit: ストップ安持ち越しフラグ
        next_earnings_date: 次回決算発表日（null時は制約なし）
    """

    symbol: str
    entry_date: datetime.date
    entry_price: float
    quantity: int
    direction: Direction
    stop_loss: float
    highest_price: float = field(init=False)
    lowest_price: float = field(init=False)
    sector: str = ""
    strategy_name: str = ""
    half_taken: bool = False
    stop_loss_hit: bool = False
    next_earnings_date: datetime.date | None = None

    def __post_init__(self) -> None:
        if "highest_price" not in self.__dict__ or self.__dict__["highest_price"] is None:
            object.__setattr__(self, "highest_price", self.entry_price)
        if "lowest_price" not in self.__dict__ or self.__dict__["lowest_price"] is None:
            object.__setattr__(self, "lowest_price", self.entry_price)
