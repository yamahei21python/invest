"""portfolio/database.py — SQLite ポートフォリオDB"""
from __future__ import annotations

import datetime
import sqlite3
from typing import Any

from core.models import Direction, ExitReason, Position


class PortfolioDB:
    """ポートフォリオ管理用SQLiteデータベース。

    WALモード必須。positions / trades / daily_pnl の3テーブルを管理。
    """

    def __init__(self, db_path: str) -> None:
        """初期化。

        Args:
            db_path: SQLiteファイルのパス
        """
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.row_factory = sqlite3.Row
        self._ensure_schema_version()
        self._create_tables()

    def _ensure_schema_version(self) -> None:
        """PRAGMA user_version でスキーマバージョン管理。"""
        cursor = self.conn.execute("PRAGMA user_version")
        version = cursor.fetchone()[0]
        if version == 0:
            self.conn.execute("PRAGMA user_version = 1")

    def _create_tables(self) -> None:
        """DDL — CREATE TABLE IF NOT EXISTS で冪等性担保。"""
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS positions (
            code TEXT PRIMARY KEY,
            entry_date TEXT NOT NULL,
            avg_price REAL NOT NULL,
            quantity INTEGER NOT NULL,
            stop_loss REAL NOT NULL,
            direction TEXT NOT NULL,
            strategy_name TEXT NOT NULL,
            highest_price REAL NOT NULL,
            lowest_price REAL NOT NULL,
            half_taken INTEGER DEFAULT 0,
            stop_loss_hit INTEGER DEFAULT 0,
            next_earnings_date TEXT,
            sector TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL,
            side TEXT NOT NULL,
            date TEXT NOT NULL,
            price REAL NOT NULL,
            quantity INTEGER NOT NULL,
            pnl REAL DEFAULT 0,
            reason TEXT,
            strategy_name TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS daily_pnl (
            date TEXT PRIMARY KEY,
            total_assets REAL NOT NULL,
            cash REAL NOT NULL,
            position_value REAL NOT NULL
        );
        """)

    def open_position(self, pos: Position) -> None:
        """ポジション開設。

        Args:
            pos: 開設するポジション
        """
        self.conn.execute(
            """INSERT OR REPLACE INTO positions
            (code, entry_date, avg_price, quantity, stop_loss, direction,
             strategy_name, highest_price, lowest_price, half_taken,
             stop_loss_hit, next_earnings_date, sector)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                pos.symbol,
                pos.entry_date.isoformat(),
                pos.entry_price,
                pos.quantity,
                pos.stop_loss,
                pos.direction.value,
                pos.strategy_name,
                pos.highest_price,
                pos.lowest_price,
                1 if pos.half_taken else 0,
                1 if pos.stop_loss_hit else 0,
                pos.next_earnings_date.isoformat() if pos.next_earnings_date else None,
                pos.sector,
            ),
        )
        self.conn.commit()

    def close_position(
        self,
        symbol: str,
        exit_price: float,
        reason: ExitReason,
        quantity: int | None = None,
    ) -> float:
        """ポジション決済（部分決済対応）。

        Args:
            symbol: 銘柄コード
            exit_price: 決済価格
            reason: エグジット理由
            quantity: 決済数量（None=全決済）

        Returns:
            損益額
        """
        cursor = self.conn.execute(
            "SELECT * FROM positions WHERE code = ?", (symbol,)
        )
        row = cursor.fetchone()
        if row is None:
            return 0.0

        entry_price = row["avg_price"]
        direction = Direction(row["direction"])
        current_qty = row["quantity"]

        if quantity is None:
            quantity = current_qty

        if quantity <= 0 or quantity > current_qty:
            return 0.0

        # 損益計算
        if direction == Direction.LONG:
            pnl = (exit_price - entry_price) * quantity
            side = "SELL"
        else:
            pnl = (entry_price - exit_price) * quantity
            side = "COVER"

        # トレード記録
        direction_code = direction.value
        self.conn.execute(
            """INSERT INTO trades
            (code, side, date, price, quantity, pnl, reason, strategy_name)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                symbol, side, datetime.date.today().isoformat(),
                exit_price, quantity, pnl, reason.value,
                row["strategy_name"],
            ),
        )

        # ポジション更新
        remaining = current_qty - quantity
        if remaining > 0:
            self.conn.execute(
                """UPDATE positions SET quantity = ? WHERE code = ?""",
                (remaining, symbol),
            )
        else:
            self.conn.execute("DELETE FROM positions WHERE code = ?", (symbol,))

        self.conn.commit()
        return pnl

    def get_open_positions(self) -> list[Position]:
        """全オープンポジション取得。

        Returns:
            Position のリスト
        """
        cursor = self.conn.execute("SELECT * FROM positions")
        positions: list[Position] = []
        for row in cursor.fetchall():
            pos = Position(
                symbol=row["code"],
                entry_date=datetime.date.fromisoformat(row["entry_date"]),
                entry_price=row["avg_price"],
                quantity=row["quantity"],
                direction=Direction(row["direction"]),
                stop_loss=row["stop_loss"],
                sector=row["sector"],
                strategy_name=row["strategy_name"],
            )
            pos.highest_price = row["highest_price"]
            pos.lowest_price = row["lowest_price"]
            pos.half_taken = bool(row["half_taken"])
            pos.stop_loss_hit = bool(row["stop_loss_hit"])
            pos.next_earnings_date = (
                datetime.date.fromisoformat(row["next_earnings_date"])
                if row["next_earnings_date"] else None
            )
            positions.append(pos)
        return positions

    def update_position(self, symbol: str, **fields: Any) -> None:
        """汎用フィールド更新。

        check_exits 後の position 状態を DB に永続化する。
        対応フィールド: stop_loss, highest_price, lowest_price,
                       half_taken, stop_loss_hit, quantity, next_earnings_date

        Args:
            symbol: 銘柄コード
            **fields: 更新するフィールド名と値
        """
        allowed = {
            "stop_loss", "highest_price", "lowest_price",
            "half_taken", "stop_loss_hit", "quantity",
            "next_earnings_date",
        }
        updates: list[str] = []
        values: list[Any] = []

        for key, val in fields.items():
            if key not in allowed:
                continue
            if key == "half_taken":
                updates.append(f"{key} = ?")
                values.append(1 if val else 0)
            elif key == "stop_loss_hit":
                updates.append(f"{key} = ?")
                values.append(1 if val else 0)
            elif key == "next_earnings_date":
                updates.append(f"{key} = ?")
                values.append(val.isoformat() if val else None)
            elif key == "quantity":
                updates.append(f"{key} = ?")
                values.append(val)
            else:
                updates.append(f"{key} = ?")
                values.append(val)

        if updates:
            values.append(symbol)
            self.conn.execute(
                f"UPDATE positions SET {', '.join(updates)} WHERE code = ?",
                values,
            )
            self.conn.commit()

    def record_daily_pnl(
        self,
        date: datetime.date,
        total_assets: float,
        cash: float,
        position_value: float,
    ) -> None:
        """日次PnL記録。

        Args:
            date: 日付
            total_assets: 総資産
            cash: 現金残高
            position_value: ポジション評価額
        """
        self.conn.execute(
            """INSERT OR REPLACE INTO daily_pnl
            (date, total_assets, cash, position_value)
            VALUES (?, ?, ?, ?)""",
            (date.isoformat(), total_assets, cash, position_value),
        )
        self.conn.commit()

    def get_weekly_trades(self) -> list[dict[str, Any]]:
        """週次レビュー用: 直近1週間の取引一覧。

        Returns:
            トレードのdictリスト
        """
        cursor = self.conn.execute(
            """SELECT * FROM trades
            WHERE date >= date('now', '-7 days')
            ORDER BY date DESC"""
        )
        return [dict(row) for row in cursor.fetchall()]
