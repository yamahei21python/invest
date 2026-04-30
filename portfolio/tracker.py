"""portfolio/tracker.py — PnL追跡・レポート生成"""
from __future__ import annotations

from typing import TYPE_CHECKING

from core.models import Direction, ExitSignal, Position

if TYPE_CHECKING:
    from portfolio.database import PortfolioDB


class PnLTracker:
    """損益追跡 — 取引記録・週次レポート生成。

    実運用時の取引記録を管理し、週次レビュー用のレポートを生成する。
    """

    def __init__(self, db: PortfolioDB) -> None:
        """初期化。

        Args:
            db: PortfolioDB インスタンス
        """
        self.db = db
        self._realized_pnl: float = 0.0

    def record_trade(
        self,
        position: Position,
        exit_signal: ExitSignal,
    ) -> float:
        """取引を記録し、損益を返す。

        Args:
            position: 決済対象ポジション
            exit_signal: エグジットシグナル

        Returns:
            損益額
        """
        pnl = self.db.close_position(
            position.symbol,
            exit_signal.price,
            exit_signal.reason,
            exit_signal.quantity,
        )
        self._realized_pnl += pnl
        return pnl

    def calc_total_pnl(self) -> float:
        """未実現+実現損益の合計。

        現在は実現損益のみ。未実現損益の計算は portfolio 評価時に実施。

        Returns:
            総損益額
        """
        return self._realized_pnl

    def generate_weekly_report(self) -> str:
        """週次レビュー用レポート生成。

        Returns:
            レポート文字列
        """
        trades = self.db.get_weekly_trades()
        if not trades:
            return "【週次レポート】今週の取引なし"

        lines: list[str] = []
        lines.append("=" * 50)
        lines.append("【週次レポート】")
        lines.append(f"取引数: {len(trades)}")
        lines.append("-" * 50)
        lines.append(f"{'銘柄':<10} {'売買':<6} {'日付':<12} {'価格':<10} {'数量':<8} {'損益':<10} {'理由':<6}")
        lines.append("-" * 50)

        total_pnl = 0.0
        for t in trades:
            pnl = t.get("pnl", 0.0) or 0.0
            total_pnl += pnl
            lines.append(
                f"{t.get('code', ''):<10} {t.get('side', ''):<6} "
                f"{t.get('date', ''):<12} {t.get('price', 0.0):>8.1f} "
                f"{t.get('quantity', 0):<8} {pnl:>8.0f} "
                f"{t.get('reason', ''):<6}"
            )

        lines.append("-" * 50)
        lines.append(f"週次損益合計: {total_pnl:,.0f} 円")
        lines.append("=" * 50)

        return "\n".join(lines)
