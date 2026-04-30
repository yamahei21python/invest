"""portfolio/position.py — ポジション管理"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from portfolio.database import PortfolioDB


class PositionManager:
    """ポジション管理 — 新規エントリー制限・セクターエクスポージャー管理。

    新規ポジション開設前に以下の制限をチェック:
    1. max_positions: 同時保有数上限
    2. max_sector_pct: 同一セクターへの集中制限
    3. min_position_pct: ポジション下限（資金効率）
    """

    def __init__(self, db: PortfolioDB, config: dict) -> None:
        """初期化。

        Args:
            db: PortfolioDB インスタンス
            config: 設定dict（risk セクション）
        """
        self.db = db
        risk = config.get("risk", {})
        self.max_positions = risk.get("max_positions", 5)
        self.max_sector_pct = risk.get("max_sector_pct", 30.0)
        self.min_position_pct = risk.get("min_position_pct", 10.0)

    def can_open(self, new_sector: str, capital: float) -> bool:
        """新規ポジション可能か判定。

        Args:
            new_sector: 新規ポジションのセクター名
            capital: 現在の総資本

        Returns:
            True=エントリー可
        """
        positions = self.db.get_open_positions()

        # 保有数上限チェック
        if len(positions) >= self.max_positions:
            return False

        # セクター集中チェック
        sector_exposure = self._calc_sector_exposure(positions)
        current_sector_value = sector_exposure.get(new_sector, 0.0)

        # 最小ポジションサイズ（min_position_pct）を加味
        min_position_value = capital * (self.min_position_pct / 100.0)
        new_position_value = min_position_value  # 最小でもこれ以上

        if capital <= 0:
            return False

        total_exposure = sum(sector_exposure.values()) + new_position_value
        new_sector_total = current_sector_value + new_position_value
        sector_pct = (new_sector_total / capital) * 100.0

        return sector_pct < self.max_sector_pct

    def get_sector_exposure(self) -> dict[str, float]:
        """セクター別エクスポージャー取得。

        Returns:
            {sector_name: total_value} の dict
        """
        positions = self.db.get_open_positions()
        return self._calc_sector_exposure(positions)

    @staticmethod
    def _calc_sector_exposure(
        positions: list,
    ) -> dict[str, float]:
        """ポジション一覧からセクター別エクスポージャーを計算。

        Args:
            positions: Position のリスト

        Returns:
            {sector_name: total_position_value}
        """
        exposure: dict[str, float] = {}
        for pos in positions:
            value = pos.entry_price * pos.quantity
            exposure[pos.sector] = exposure.get(pos.sector, 0.0) + value
        return exposure
