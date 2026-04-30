"""core/interfaces — DataSource, Strategy, Notifier の抽象基底クラス"""
from abc import ABC, abstractmethod

import polars as pl

from core.models import ExitSignal, MarketCondition, Position


class DataSource(ABC):
    """データ取得の抽象基底クラス（OHLCV対応ソース用）。

    YahooFetcher等のOHLCV取得ソースが実装する。
    """

    @abstractmethod
    def get_ohlcv(self, symbol: str, start: str, end: str) -> pl.DataFrame:
        """銘柄のOHLCVデータをPolars DataFrameで返す

        Args:
            symbol: 銘柄コード（例: "7203.T"）
            start: 開始日（YYYY-MM-DD）
            end: 終了日（YYYY-MM-DD）

        Returns:
            pl.DataFrame: Date, symbol, Open, High, Low, Close, Volume
        """

    @abstractmethod
    def get_stock_list(self) -> pl.DataFrame:
        """全銘柄リストを返す

        Returns:
            pl.DataFrame: symbol, name, sector, market_cap 列
        """


class Strategy(ABC):
    """戦略プラグインの抽象基底クラス

    新戦略はこのABCを継承し、4つのabstractmethodを実装する。
    クラス変数 name に戦略名を設定し、@register(name) でレジストリに登録。
    """

    name: str
    config: dict

    @abstractmethod
    def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
        """エントリーシグナル生成（ベクター演算のみ。forループ禁止）

        Args:
            df: OHLCV + 指標列を含むPolars DataFrame。
                 単一銘柄の全期間データを想定。
                 必須カラム: Date, Open, High, Low, Close, Volume,
                             high_252, vol_ma20, is_new_high, next_earnings_date,
                             sector, symbol, market_cap

        Returns:
            pl.DataFrame: 入力と同じ行数のDataFrame。
            "Date"列（Date）, "symbol"列（String）, "signal"列（Boolean）を持つ。
            バックテスト時に _pivot_signals で wide フォーマットに変換。
        """

    @abstractmethod
    def check_exits(
        self,
        positions: list[Position],
        market_data: dict[str, pl.DataFrame],
    ) -> list[ExitSignal]:
        """実運用時のエグジット判定。バックテスト時は呼ばれない。

        Args:
            positions: 保有中のポジション一覧
            market_data: key=symbol, value=直近数日のOHLCV DataFrame

        Returns:
            エグジット対象のExitSignalリスト
        """

    @abstractmethod
    def should_trade(self, market_data: pl.DataFrame) -> MarketCondition:
        """市場環境判定。GREEN/REDの解釈は戦略側にカプセル化。

        Args:
            market_data: 市場データDataFrame。必須カラム:
              - Close (Float64): 日経平均終値
              - VI_Close (Float64): 日経VI終値（volatility_source="vi"時）
              - HV20 (Float64): 20日ヒストリカルボラティリティ（年率%）

        Returns:
            MarketCondition: GREEN（エントリー許可） or RED（エントリー停止）
        """

    @abstractmethod
    def calculate_size(
        self,
        capital: float,
        entry_price: float,
        stop_loss: float,
    ) -> int:
        """ポジションサイズ計算（株数）

        Args:
            capital: 利用可能資金
            entry_price: エントリー価格
            stop_loss: 損切り価格

        Returns:
            株数（整数）。エントリー不可時は0
        """


class Notifier(ABC):
    """通知の抽象基底クラス

    Console, Discord等の通知チャネルはこのABCを実装する。
    """

    @abstractmethod
    def send(self, title: str, message: str) -> None:
        """通知送信

        Args:
            title: 通知タイトル
            message: 通知本文
        """
