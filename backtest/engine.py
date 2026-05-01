"""backtest/engine.py — バックテスト実行エンジン"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import polars as pl
import vectorbt as vbt

from core.config import StrategyConfig

if TYPE_CHECKING:
    from core.interfaces import Strategy
    from data.pipeline import DataPipeline


@dataclass
class BacktestResult:
    """バックテスト結果コンテナ"""
    portfolio: vbt.Portfolio | None
    trades: pd.DataFrame | None
    equity_curve: pd.Series | None


class BacktestEngine:
    """バックテスト実行エンジン

    デフォルト: EventSimulator（自前イベント駆動）を使用。
    use_simulator=False で従来の vectorbt from_signals を使用（後方互換）。
    """

    def __init__(
        self,
        strategy: Strategy,
        config: dict,
        pipeline: DataPipeline,
        *,
        use_simulator: bool = True,
    ) -> None:
        """初期化。

        Args:
            strategy: 戦略インスタンス
            config: 全体設定（backtestセクション含む）
            pipeline: DataPipeline（指標計算用）
            use_simulator: True=EventSimulator, False=vectorbt
        """
        self.strategy = strategy
        self.config = config
        self.pipeline = pipeline
        self._strat_cfg = StrategyConfig.from_dict(strategy.config)
        self._use_simulator = use_simulator

    def run(
        self,
        data: dict[str, pl.DataFrame],
        start: str,
        end: str,
        market_index_df: pl.DataFrame | None = None,
    ) -> BacktestResult:
        """バックテスト実行。

        Args:
            data: {symbol: OHLCV DataFrame} の dict
            start: 開始日（YYYY-MM-DD）
            end: 終了日（YYYY-MM-DD）
            market_index_df: 日経平均/S&P500 OHLCV（should_trade用）

        Returns:
            BacktestResult: ポートフォリオ・取引・エクイティカーブ
        """
        if self._use_simulator:
            from backtest.simulator import EventSimulator

            sim = EventSimulator(self.strategy, self.pipeline, self.config)
            return sim.run(data, market_index_df, start, end)

        return self._run_vectorbt(data, start, end)

    def _run_vectorbt(
        self,
        data: dict[str, pl.DataFrame],
        start: str,
        end: str,
    ) -> BacktestResult:
        """バックテスト実行。

        Args:
            data: {symbol: OHLCV DataFrame} の dict
            start: 開始日（YYYY-MM-DD）
            end: 終了日（YYYY-MM-DD）

        Returns:
            BacktestResult: ポートフォリオ・取引・エクイティカーブ
        """
        signals = self._prepare_signals(data)
        if not signals:
            return BacktestResult(portfolio=None, trades=None, equity_curve=None)

        wide_result = self._build_wide_dataframes(data, signals)
        if wide_result is None:
            return BacktestResult(portfolio=None, trades=None, equity_curve=None)
        wide_signals, close_wide, open_wide, wide_exits = wide_result

        # vectorbt 実行
        bt_config = self.config.get("backtest", {})
        stop_pct = self._strat_cfg.exit.stop_loss_pct / 100.0
        tp_pct = self._strat_cfg.exit.take_profit_pct / 100.0
        max_pos_pct = self._strat_cfg.risk.max_position_pct / 100.0

        portfolio = vbt.Portfolio.from_signals(
            close=close_wide,
            open=open_wide,
            entries=wide_signals,
            exits=wide_exits,
            size=max_pos_pct,     # 全資金ではなく20%ずつ
            size_type="percent",  # ポートフォリオに対する割合
            sl_stop=stop_pct,
            tp_stop=tp_pct,
            stop_entry_price=1,  # Price: entry price 基準
            init_cash=bt_config.get("initial_capital", 1_000_000),
            cash_sharing=True,
            fees=bt_config.get("commission_pct", 0.001),
            slippage=bt_config.get("slippage_pct", 0.0005),
            freq="D",
        )

        # 結果取得
        trades = portfolio.trades.records_readable if hasattr(portfolio.trades, "records_readable") else pd.DataFrame()
        # vbt API互換: value_acc_gross(old) → asset_value / value()(new)
        equity: pd.Series = pd.Series(dtype=float)
        try:
            if hasattr(portfolio, "value_acc_gross"):
                equity = portfolio.value_acc_gross.to_frame().iloc[:, 0]
            elif hasattr(portfolio, "asset_value"):
                av = portfolio.asset_value
                equity = av() if callable(av) else av
            elif hasattr(portfolio, "value"):
                v = portfolio.value
                equity = v() if callable(v) else v
        except Exception:
            pass
        equity.name = "equity"

        return BacktestResult(portfolio=portfolio, trades=trades, equity_curve=equity)

    def _prepare_signals(self, data: dict[str, pl.DataFrame]) -> list[pl.DataFrame]:
        """各symbolにpipeline → strategy.generate_signals を適用しsignals収集。

        Args:
            data: {symbol: OHLCV DataFrame} の dict

        Returns:
            シグナルDataFrameのリスト（空の場合あり）
        """
        signals: list[pl.DataFrame] = []

        for symbol, df in data.items():
            # 1. 指標計算
            featured = self.pipeline.add_features(df)

            # 2. シグナル生成
            sig = self.strategy.generate_signals(featured)
            if not sig.is_empty() and "signal" in sig.columns:
                signals.append(sig)

        return signals

    def _build_wide_dataframes(
        self,
        data: dict[str, pl.DataFrame],
        signals: list[pl.DataFrame],
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame] | None:
        """pivot + shift + wide Close/Open構築 + time_stop exits生成。

        Args:
            data: {symbol: OHLCV DataFrame} の dict
            signals: _prepare_signals() の出力

        Returns:
            (wide_signals, close_wide, open_wide, wide_exits) のタプル。
            共通columnsがない場合は None。
        """
        # wide フォーマットに pivot
        wide_signals = self._pivot_signals(signals)
        # same_close 以外は shift(1) で next_open 執行
        execution = self._strat_cfg.entry.execution
        if execution == "next_open":
            wide_signals = wide_signals.shift(1).fillna(False)

        # Close 価格も wide に pivot（vectorbt に渡す）
        close_data = {
            symbol: df.sort("Date").to_pandas().set_index("Date")["Close"]
            for symbol, df in data.items()
        }
        close_wide = pd.DataFrame(close_data)
        close_wide.index = pd.to_datetime(close_wide.index)

        # open 価格も取得（next_open 執行用）
        if execution == "next_open":
            open_data = {
                symbol: df.sort("Date").to_pandas().set_index("Date")["Open"]
                for symbol, df in data.items()
            }
            open_wide = pd.DataFrame(open_data)
            open_wide.index = pd.to_datetime(open_wide.index)
        else:
            open_wide = close_wide

        # wide_signals と close/open の index + columns を厳密に一致させる
        # signal 側の columns (symbol) に限定 → index を union で統一
        common_cols = list(set(wide_signals.columns) & set(close_wide.columns))
        if not common_cols:
            return None
        all_idx = close_wide.index.union(wide_signals.index).sort_values()
        wide_signals = wide_signals.reindex(index=all_idx, columns=common_cols).fillna(False).astype(bool)
        close_wide = close_wide.reindex(index=all_idx, columns=common_cols).ffill().astype(np.float64)
        open_wide = open_wide.reindex(index=all_idx, columns=common_cols).ffill().astype(np.float64)

        # time_stop exit signals — entryからN日後にexit
        # vbtのsl/tpと競合させるため exits パラメータで渡す
        time_stop_days = self._strat_cfg.exit.time_stop_days
        wide_exits = self._build_time_stop_exits(wide_signals, all_idx, common_cols, time_stop_days)

        return wide_signals, close_wide, open_wide, wide_exits

    @staticmethod
    def _build_time_stop_exits(
        wide_signals: pd.DataFrame,
        all_idx: pd.DatetimeIndex,
        common_cols: list[str],
        time_stop_days: int,
    ) -> pd.DataFrame:
        """time_stop: entryからN日後にexit signalを生成。

        各symbolの各entryに対して、entry_date + N日後に True を立てる。
        vbtはSL/TPとexit signalを自動で優先度判定する。

        Args:
            wide_signals: shift済みのentries (bool DataFrame)
            all_idx: 統合index
            common_cols: 共通columns
            time_stop_days: タイムストップ日数

        Returns:
            exit signals (bool DataFrame), shape = wide_signals と同じ
        """
        import datetime as dt

        wide_exits = pd.DataFrame(False, index=all_idx, columns=common_cols)

        for col in common_cols:
            entry_dates = wide_signals.index[wide_signals[col] == True]
            for entry_date in entry_dates:
                ts_date = entry_date + dt.timedelta(days=time_stop_days)
                # ts_dateがindex範囲内ならexit=True
                if ts_date in all_idx:
                    wide_exits.loc[ts_date, col] = True

        return wide_exits

    def _pivot_signals(
        self, signals: list[pl.DataFrame],
    ) -> pd.DataFrame:
        """複数銘柄のシグナルを wide フォーマットに変換。

        Args:
            signals: [{Date, symbol, signal}] のリスト

        Returns:
            pd.DataFrame: index=Date, columns=symbol, values=signal
        """
        if not signals:
            return pd.DataFrame()

        # 全日付の和集合を取得
        all_dates: set[datetime.date] = set()
        for s in signals:
            dates = s["Date"].to_list()
            all_dates.update(dates)

        date_list = sorted(all_dates)
        wide: dict[str, list[bool | None]] = {}
        index_map: dict[str, dict[datetime.date, bool | None]] = {}

        for s in signals:
            symbol = s["symbol"][0] if not s.is_empty() and s["symbol"].len() > 0 else "unknown"
            sig_list = s["signal"].to_list()
            date_sig_list = s["Date"].to_list()
            index_map[symbol] = dict(zip(date_sig_list, sig_list))

        for symbol in index_map:
            wide[symbol] = [index_map[symbol].get(d, False) for d in date_list]

        df = pd.DataFrame(wide, index=pd.to_datetime(date_list))
        return df


