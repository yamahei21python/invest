"""backtest/simulator.py — Event-driven バックテストシミュレータ.

vectorbt の from_signals() に代わり、プロジェクト独自の exit_rules を直接適用。
日々のバーを逐次処理し、エントリー・エグジット・ポジション管理を再現する。
"""
from __future__ import annotations

import datetime

import polars as pl

from backtest.engine import BacktestResult
from core.config import StrategyConfig
from core.models import Direction, ExitReason, MarketCondition, Position
from data.calendar import TradingCalendar
from data.pipeline import DataPipeline

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.interfaces import Strategy


class EventSimulator:
    """Event-driven バックテストシミュレータ.

    指定期間の日々バーを逐次処理し、以下の順序で評価:
    1. should_trade() — 市場環境判定
    2. check_exits() — 保有ポジションのエグジット判定
    3. generate_signals() — 新規エントリーシグナル生成
    4. エクイティ記録

    Attributes:
        strategy: 戦略インスタンス。
        pipeline: 指標計算パイプライン。
        config: 全体設定 dict。
        cfg: 戦略設定（型付き）。
        bt_config: バックテスト設定 dict。
        commission: 手数料率。
        slippage: スリッページ率。
        init_cash: 初期資金。
        calendar: 営業日カレンダー。
    """

    def __init__(
        self,
        strategy: Strategy,
        pipeline: DataPipeline,
        config: dict,
    ) -> None:
        """初期化.

        Args:
            strategy: 戦略インスタンス（generate_signals, check_exits, should_trade, calculate_size 実装）。
            pipeline: DataPipeline インスタンス（add_features 用）。
            config: 全体設定 dict（backtest セクション含む）。
        """
        self.strategy = strategy
        self.pipeline = pipeline
        self.config = config
        self.cfg = StrategyConfig.from_dict(strategy.config)
        self.bt_config = config.get("backtest", {})
        self.commission: float = self.bt_config.get("commission_pct", 0.001)
        self.slippage: float = self.bt_config.get("slippage_pct", 0.0005)
        self.init_cash: float = self.bt_config.get("initial_capital", 1_000_000)
        self.calendar = TradingCalendar()

    def run(
        self,
        data: dict[str, pl.DataFrame],
        market_index_df: pl.DataFrame | None,
        start: str,
        end: str,
    ) -> BacktestResult:
        """バックテスト実行. 日次バーを逐次処理.

        Args:
            data: {symbol: OHLCV DataFrame}。Date, symbol, OHLCV 列。
            market_index_df: 日経平均/S&P500 OHLCV（should_trade 用）。None 可。
            start: 開始日（YYYY-MM-DD）。
            end: 終了日（YYYY-MM-DD）。

        Returns:
            BacktestResult（portfolio=None, trades=pd.DataFrame, equity_curve=pd.Series）。
        """
        start_dt = datetime.date.fromisoformat(start)
        end_dt = datetime.date.fromisoformat(end)

        # --- 準備: 全取引日抽出 ---
        all_dates: list[datetime.date] = []
        for symbol, df in data.items():
            if "Date" in df.columns:
                dates = df["Date"].to_list()
                all_dates.extend(d for d in dates if isinstance(d, datetime.date))
        all_dates = sorted(set(all_dates))
        all_dates = [d for d in all_dates if start_dt <= d <= end_dt]

        if not all_dates:
            return BacktestResult(portfolio=None, trades=None, equity_curve=None)

        # --- 準備: 市場データ ---
        if market_index_df is not None and not market_index_df.is_empty():
            market_df = self.pipeline.get_market_data(market_index_df, start, end)
        else:
            market_df = pl.DataFrame()

        # --- 準備: symbol別 DataFrame（Date昇順） ---
        sorted_data: dict[str, pl.DataFrame] = {
            sym: df.sort("Date") for sym, df in data.items()
        }

        # --- 準備: sector map ---
        sector_map: dict[str, str] = {}
        for symbol, df in sorted_data.items():
            if "sector" in df.columns:
                row = df.select("sector").drop_nulls()
                if not row.is_empty():
                    sector_map[symbol] = row.row(0, named=True)["sector"]

        # --- 状態変数 ---
        cash = self.init_cash
        open_positions: list[Position] = []
        trades: list[dict] = []
        equity_dates: list[datetime.date] = []
        equity_values: list[float] = []

        # --- 日次ループ ---
        for date in all_dates:
            # 当日のバーを取得
            bar_data: dict[str, dict[str, float]] = {}
            for symbol, df in sorted_data.items():
                match = df.filter(pl.col("Date") == date)
                if not match.is_empty():
                    row = match.row(0, named=True)
                    bar_data[symbol] = {
                        "open": float(row["Open"]),
                        "high": float(row["High"]),
                        "low": float(row["Low"]),
                        "close": float(row["Close"]),
                        "volume": float(row.get("Volume", 0)),
                    }

            # --- should_trade ---
            if market_df.is_empty():
                market_ok = True  # 市場データなし時はGREEN扱い
            else:
                daily_market = market_df.filter(pl.col("Date") == date)
                if daily_market.is_empty():
                    market_ok = True  # 当日データなし時もGREEN
                else:
                    market_ok = (
                        self.strategy.should_trade(daily_market) == MarketCondition.GREEN
                    )

            # --- check_exits ---
            exit_market_data: dict[str, pl.DataFrame] = {}
            for pos in open_positions:
                if pos.symbol in bar_data:
                    bar = bar_data[pos.symbol]
                    exit_market_data[pos.symbol] = pl.DataFrame([{
                        "Date": date,
                        "Open": bar["open"],
                        "High": bar["high"],
                        "Low": bar["low"],
                        "Close": bar["close"],
                    }])

            # check_exits は Position を mutate（half_taken, stop_loss_hit, quantity 等）
            exit_signals = self.strategy.check_exits(
                open_positions, exit_market_data,
            )

            # --- エグジット処理 ---
            for sig in exit_signals:
                pos = _find_position(open_positions, sig.symbol)
                if pos is None:
                    continue
                proceeds = sig.price * sig.quantity * (1 - self.commission)
                cash += proceeds
                entry_cost = pos.entry_price * sig.quantity * (1 + self.commission)
                pnl = proceeds - entry_cost
                trades.append({
                    "symbol": sig.symbol,
                    "entry_date": pos.entry_date,
                    "entry_price": pos.entry_price,
                    "exit_date": sig.date,
                    "exit_price": sig.price,
                    "quantity": sig.quantity,
                    "pnl": pnl,
                    "exit_reason": sig.reason.value,
                })
                if sig.quantity >= pos.quantity:
                    open_positions.remove(pos)
                else:
                    pos.quantity -= sig.quantity

            # --- 新規エントリー ---
            if market_ok:
                entry_signals = self._generate_entry_signals(
                    sorted_data, bar_data, date,
                )
                for symbol in entry_signals:
                    if len(open_positions) >= self.cfg.risk.max_positions:
                        break
                    if symbol not in bar_data:
                        continue
                    if any(p.symbol == symbol for p in open_positions):
                        continue

                    bar = bar_data[symbol]
                    sector = sector_map.get(symbol, "")

                    # セクター集中度チェック
                    total_value = cash + sum(
                        p.quantity * bar_data.get(p.symbol, {}).get(
                            "close", p.entry_price,
                        )
                        for p in open_positions
                    )
                    if total_value > 0:
                        sector_value = sum(
                            p.quantity * bar_data.get(p.symbol, {}).get(
                                "close", p.entry_price,
                            )
                            for p in open_positions
                            if p.sector == sector
                        )
                        if (
                            sector_value / total_value * 100
                            >= self.cfg.risk.max_sector_pct
                        ):
                            continue

                    # ポジションサイジング
                    entry_price = bar["open"]
                    stop_loss = entry_price * (
                        1 - self.cfg.exit.stop_loss_pct / 100
                    )
                    qty = self.strategy.calculate_size(cash, entry_price, stop_loss)
                    if qty <= 0:
                        continue

                    # 資金チェック
                    cost = entry_price * qty * (1 + self.commission + self.slippage)
                    if cost > cash:
                        continue

                    # エントリー実行
                    cash -= cost
                    pos = Position(
                        symbol=symbol,
                        entry_date=date,
                        entry_price=entry_price,
                        quantity=qty,
                        direction=Direction.LONG,
                        stop_loss=stop_loss,
                        sector=sector,
                        strategy_name=self.strategy.name,
                    )
                    open_positions.append(pos)

            # --- エクイティ記録 ---
            pos_value = sum(
                p.quantity * bar_data.get(p.symbol, {}).get(
                    "close", p.entry_price,
                )
                for p in open_positions
            )
            equity_dates.append(date)
            equity_values.append(cash + pos_value)

        # --- 結果構築 ---
        trades_df = (
            pl.DataFrame(trades).sort("entry_date", "exit_date").to_pandas()
            if trades
            else pl.DataFrame(
                schema={
                    "symbol": pl.Utf8,
                    "entry_date": pl.Date,
                    "entry_price": pl.Float64,
                    "exit_date": pl.Date,
                    "exit_price": pl.Float64,
                    "quantity": pl.Int64,
                    "pnl": pl.Float64,
                    "exit_reason": pl.Utf8,
                },
            ).to_pandas()
        )
        equity_series = (
            pl.DataFrame({
                "date": equity_dates,
                "equity": equity_values,
            })
            .sort("date")
            .to_pandas()
            .set_index("date")["equity"]
        )
        equity_series.index = equity_series.index.astype("datetime64[ns]")
        equity_series.name = "equity"

        return BacktestResult(
            portfolio=None,
            trades=trades_df,
            equity_curve=equity_series,
        )

    def _generate_entry_signals(
        self,
        data: dict[str, pl.DataFrame],
        bar_data: dict[str, dict[str, float]],
        date: datetime.date,
    ) -> list[str]:
        """指定日のエントリーシグナルを生成.

        pipeline.add_features() → strategy.generate_signals() を適用し、
        当日の signal=True 銘柄リストを返す。ルックアヘッド防止: 当日までのデータのみ使用。

        Args:
            data: {symbol: OHLCV DataFrame}（Date 昇順）。
            bar_data: 当日のバー {symbol: {open, high, low, close, volume}}。
            date: 対象日。

        Returns:
            signal=True の symbol リスト。
        """
        signals: list[str] = []
        for symbol, df in data.items():
            if symbol not in bar_data:
                continue
            df_until = df.filter(pl.col("Date") <= date)
            if df_until.is_empty():
                continue
            featured = self.pipeline.add_features(df_until)
            sig_df = self.strategy.generate_signals(featured)
            if sig_df.is_empty():
                continue
            today_sig = sig_df.filter(
                (pl.col("Date") == date) & (pl.col("signal") == True),
            )
            if not today_sig.is_empty():
                signals.append(symbol)
        return signals


def _find_position(
    positions: list[Position],
    symbol: str,
) -> Position | None:
    """ポジションリストから指定 symbol を検索.

    Args:
        positions: 保有中ポジションリスト。
        symbol: 検索対象の銘柄コード。

    Returns:
        一致する Position。見つからない場合は None。
    """
    for pos in positions:
        if pos.symbol == symbol:
            return pos
    return None
