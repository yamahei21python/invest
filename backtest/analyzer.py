"""backtest/analyzer.py — バックテスト結果分析"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from backtest.engine import BacktestResult


@dataclass
class AnalysisReport:
    """バックテスト分析結果"""
    total_return: float
    cagr: float
    max_drawdown: float
    sharpe_ratio: float
    sortino_ratio: float
    win_rate: float
    profit_factor: float
    payoff_ratio: float
    total_trades: int
    avg_holding_days: float
    avg_win: float
    avg_loss: float


class BacktestAnalyzer:
    """バックテスト結果から統計指標を抽出"""

    def analyze(self, result: BacktestResult) -> AnalysisReport:
        """バックテスト結果から統計指標を抽出.

        portfolio=None（EventSimulator）の場合は trades + equity_curve から直接計算。
        portfolio あり（legacy vectorbt）の場合は従来ロジック。

        Args:
            result: BacktestResult

        Returns:
            AnalysisReport: 各種統計指標
        """
        if result.portfolio is None:
            return self._analyze_from_trades(result)

        return self._analyze_vbt(result)

    def _analyze_from_trades(self, result: BacktestResult) -> AnalysisReport:
        """trades + equity_curve から統計指標を直接計算（vectorbt 非依存）.

        Args:
            result: BacktestResult（portfolio=None）

        Returns:
            AnalysisReport
        """
        eq = result.equity_curve
        trades_df = result.trades

        # データなし
        if eq is None or len(eq) == 0:
            return self._empty_report()

        # total_return
        total_return = float(eq.iloc[-1] / eq.iloc[0] - 1) * 100 if eq.iloc[0] > 0 else 0.0

        # max_drawdown
        peak = eq.cummax()
        dd = (eq - peak) / peak * 100
        max_dd = float(dd.min()) if len(dd) > 0 else 0.0

        # sharpe
        daily_ret = eq.pct_change().dropna()
        sharpe = 0.0
        if len(daily_ret) > 1 and daily_ret.std() > 0:
            sharpe = float(daily_ret.mean() / daily_ret.std() * np.sqrt(252))

        # sortino
        sortino = 0.0
        if len(daily_ret) > 1:
            downside = daily_ret[daily_ret < 0]
            if len(downside) > 0 and downside.std() > 0:
                sortino = float(daily_ret.mean() / downside.std() * np.sqrt(252))

        # CAGR
        cagr = 0.0
        if len(eq) > 1:
            days = (eq.index[-1] - eq.index[0]).days
            if days > 0:
                years = days / 365.25
                total_mult = eq.iloc[-1] / eq.iloc[0] if eq.iloc[0] > 0 else 1.0
                if total_mult > 0 and years > 0:
                    cagr = (total_mult ** (1 / years) - 1) * 100

        # trades analysis
        if trades_df is None or trades_df.empty:
            return AnalysisReport(
                total_return=total_return, cagr=cagr, max_drawdown=max_dd,
                sharpe_ratio=sharpe, sortino_ratio=sortino, win_rate=0.0,
                profit_factor=0.0, payoff_ratio=0.0, total_trades=0,
                avg_holding_days=0.0, avg_win=0.0, avg_loss=0.0,
            )

        pnl = trades_df["pnl"].values if "pnl" in trades_df.columns else np.array([])
        total_trades = len(trades_df)

        winning = pnl[pnl > 0] if len(pnl) > 0 else np.array([])
        losing = pnl[pnl <= 0] if len(pnl) > 0 else np.array([])

        n_win = len(winning)
        win_rate = n_win / total_trades * 100 if total_trades > 0 else 0.0

        gross_win = float(winning.sum()) if len(winning) > 0 else 0.0
        gross_loss = float(abs(losing.sum())) if len(losing) > 0 else 0.0
        profit_factor = gross_win / gross_loss if gross_loss > 0 else 0.0

        avg_win = float(np.mean(winning)) if len(winning) > 0 else 0.0
        avg_loss = float(abs(np.mean(losing))) if len(losing) > 0 else 0.0
        payoff_ratio = avg_win / avg_loss if avg_loss > 0 else 0.0

        # avg holding days
        avg_holding_days = 0.0
        if "entry_date" in trades_df.columns and "exit_date" in trades_df.columns:
            entry = pd.to_datetime(trades_df["entry_date"])
            exit = pd.to_datetime(trades_df["exit_date"])
            holdings = (exit - entry).dt.days
            avg_holding_days = float(holdings.mean()) if len(holdings) > 0 else 0.0

        return AnalysisReport(
            total_return=total_return,
            cagr=cagr,
            max_drawdown=max_dd,
            sharpe_ratio=sharpe,
            sortino_ratio=sortino,
            win_rate=win_rate,
            profit_factor=profit_factor,
            payoff_ratio=payoff_ratio,
            total_trades=total_trades,
            avg_holding_days=avg_holding_days,
            avg_win=avg_win,
            avg_loss=avg_loss,
        )

    def _analyze_vbt(self, result: BacktestResult) -> AnalysisReport:
        """vectorbt Portfolio から統計指標を抽出（後方互換）.

        Args:
            result: BacktestResult（portfolio が None でない）

        Returns:
            AnalysisReport
        """
        if result.portfolio is None:
            return AnalysisReport(
                total_return=0.0, cagr=0.0, max_drawdown=0.0,
                sharpe_ratio=0.0, sortino_ratio=0.0, win_rate=0.0,
                profit_factor=0.0, payoff_ratio=0.0, total_trades=0,
                avg_holding_days=0.0, avg_win=0.0, avg_loss=0.0,
            )

        pf = result.portfolio
        try:
            stats = pf.stats()
        except (ValueError, TypeError):
            # vectorbt profit_factor 既知バグ対策: stats() が失敗したら手動計算
            stats = self._safe_stats(pf)

        total_return = float(stats.get("Total Return [%]", 0.0))
        max_dd = float(stats.get("Max Drawdown [%]", 0.0))
        sharpe = float(stats.get("Sharpe Ratio", 0.0))
        win_rate = float(stats.get("Win Rate [%]", 0.0))
        profit_factor = float(stats.get("Profit Factor", 0.0))

        # 取引分析 — WR/PF は trades_records から手計算（vbt statsはClosedのみ集計のため不正確）
        trades_df = result.trades if result.trades is not None else pd.DataFrame()
        if trades_df.empty:
            return AnalysisReport(
                total_return=total_return, cagr=0.0, max_drawdown=max_dd,
                sharpe_ratio=sharpe, sortino_ratio=0.0, win_rate=0.0,
                profit_factor=0.0, payoff_ratio=0.0, total_trades=0,
                avg_holding_days=0.0, avg_win=0.0, avg_loss=0.0,
            )

        total_trades = len(trades_df)
        pnl = trades_df["PnL"].values if "PnL" in trades_df.columns else np.array([])

        winning = pnl[pnl > 0] if len(pnl) > 0 else np.array([])
        losing = pnl[pnl <= 0] if len(pnl) > 0 else np.array([])

        # WR/PF を全trades(Closed+Open)から計算
        n_win = int(len(winning))
        n_lose = int(len(losing))
        win_rate = (n_win / total_trades * 100) if total_trades > 0 else 0.0

        gross_win = float(winning.sum()) if len(winning) > 0 else 0.0
        gross_loss = float(abs(losing.sum())) if len(losing) > 0 else 0.0
        profit_factor = gross_win / gross_loss if gross_loss > 0 else 0.0

        avg_win = float(np.mean(winning)) if len(winning) > 0 else 0.0
        avg_loss = float(abs(np.mean(losing))) if len(losing) > 0 else 0.0
        payoff_ratio = avg_win / avg_loss if avg_loss > 0 else 0.0

        # 平均保有期間
        avg_holding_days = 0.0
        if "Entry Time" in trades_df.columns and "Exit Time" in trades_df.columns:
            entry = pd.to_datetime(trades_df["Entry Time"])
            exit = pd.to_datetime(trades_df["Exit Time"])
            holdings = (exit - entry).dt.days
            avg_holding_days = float(holdings.mean()) if len(holdings) > 0 else 0.0

        # CAGR（粗略計算）
        cagr = 0.0
        if "Start" in stats and "End" in stats:
            start = pd.to_datetime(stats["Start"])
            end = pd.to_datetime(stats["End"])
            years = (end - start).days / 365.25
            if years > 0:
                cagr = ((1 + total_return / 100) ** (1 / years) - 1) * 100

        # Sortino
        sortino = 0.0
        if result.equity_curve is not None and len(result.equity_curve) > 1:
            eq = result.equity_curve
            daily_returns = eq.pct_change().dropna()
            downside = daily_returns[daily_returns < 0]
            if len(downside) > 0 and downside.std() > 0:
                annual_factor = np.sqrt(252)
                sortino = (daily_returns.mean() / downside.std()) * annual_factor

        return AnalysisReport(
            total_return=total_return,
            cagr=cagr,
            max_drawdown=max_dd,
            sharpe_ratio=sharpe,
            sortino_ratio=sortino,
            win_rate=win_rate,
            profit_factor=profit_factor,
            payoff_ratio=payoff_ratio,
            total_trades=total_trades,
            avg_holding_days=avg_holding_days,
            avg_win=avg_win,
            avg_loss=avg_loss,
        )

    def check_kpi(
        self, report: AnalysisReport, targets: dict[str, Any],
    ) -> dict[str, bool]:
        """KPIターゲット達成判定。

        Args:
            report: AnalysisReport
            targets: {kpi_name: target_value} 形式
                - 単一値（例: 2.0）: >= で比較
                - タプル（例: (40, 45)）: 範囲判定
                - 文字列（例: ">=2.0", "40-45"）: パースして判定

        Returns:
            {kpi_name: bool} — True=達成
        """
        results: dict[str, bool] = {}

        for kpi, target in targets.items():
            value = getattr(report, kpi, None)
            if value is None:
                results[kpi] = False
                continue

            if isinstance(target, (int, float)):
                results[kpi] = value >= target
            elif isinstance(target, tuple) and len(target) == 2:
                low, high = target
                results[kpi] = low <= value <= high
            elif isinstance(target, str):
                results[kpi] = self._parse_string_kpi(value, target)
            else:
                results[kpi] = False

        return results

    @staticmethod
    def _parse_string_kpi(value: float, target: str) -> bool:
        """文字列KPIをパースして判定。

        Args:
            value: 実測値
            target: ">=2.0", "<=-15.0", "40-45" 等

        Returns:
            達成ならTrue
        """
        target = target.strip()
        if target.startswith(">="):
            threshold = float(target[2:])
            return value >= threshold
        elif target.startswith("<="):
            threshold = float(target[2:])
            return value <= threshold
        elif ">" in target:
            threshold = float(target[1:])
            return value > threshold
        elif "<" in target:
            threshold = float(target[1:])
            return value < threshold
        elif "-" in target:
            parts = target.split("-")
            if len(parts) == 2:
                low, high = float(parts[0]), float(parts[1])
                return low <= value <= high
        return False

    @staticmethod
    def _safe_stats(pf) -> dict:
        """pf.stats() が vectorbt 既知バグで失敗した場合の手動計算フォールバック。

        Args:
            pf: vbt.Portfolio インスタンス

        Returns:
            統計指標 dict（stats() と互換の key）
        """
        stats: dict = {}

        try:
            returns = pf.returns()
            total_return = float(returns.add(1).prod().sub(1).mul(100).iloc[-1]) if len(returns) > 0 else 0.0
            stats["Total Return [%]"] = total_return
        except Exception:
            stats["Total Return [%]"] = 0.0

        try:
            dd = pf.drawdown()
            max_dd = float(dd.max().mul(100).iloc[-1]) if len(dd) > 0 else 0.0
            stats["Max Drawdown [%]"] = max_dd
        except Exception:
            stats["Max Drawdown [%]"] = 0.0

        try:
            stats["Sharpe Ratio"] = float(pf.sharpe_ratio().iloc[-1]) if hasattr(pf, "sharpe_ratio") else 0.0
        except Exception:
            stats["Sharpe Ratio"] = 0.0

        try:
            stats["Win Rate [%]"] = float(pf.trades.winning_total / pf.trades.total * 100) if pf.trades.total > 0 else 0.0
        except Exception:
            stats["Win Rate [%]"] = 0.0

        # profit_factor は手動計算（vectorbt バグ回避）
        stats["Profit Factor"] = 0.0
        try:
            trades_readable = pf.trades.records_readable
            if trades_readable is not None and not trades_readable.empty and "PnL" in trades_readable.columns:
                wins = trades_readable[trades_readable["PnL"] > 0]["PnL"].sum()
                losses = abs(trades_readable[trades_readable["PnL"] < 0]["PnL"].sum())
                stats["Profit Factor"] = float(wins / losses) if losses > 0 else 0.0
        except Exception:
            pass

        return stats

    @staticmethod
    def _empty_report() -> AnalysisReport:
        """空の AnalysisReport を返す。"""
        return AnalysisReport(
            total_return=0.0, cagr=0.0, max_drawdown=0.0,
            sharpe_ratio=0.0, sortino_ratio=0.0, win_rate=0.0,
            profit_factor=0.0, payoff_ratio=0.0, total_trades=0,
            avg_holding_days=0.0, avg_win=0.0, avg_loss=0.0,
        )
