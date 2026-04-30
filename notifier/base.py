"""notifier/base.py — コンソール通知"""
from __future__ import annotations

from core.interfaces import Notifier


class ConsoleNotifier(Notifier):
    """ターミナル出力による通知"""

    def send(self, title: str, message: str) -> None:
        """ターミナルにフォーマット出力。

        Args:
            title: 通知タイトル
            message: 通知本文
        """
        print(f"=== {title} ===")
        print(message)
        print()
