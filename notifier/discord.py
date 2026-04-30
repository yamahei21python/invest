"""notifier/discord.py — Discord Webhook通知"""
from __future__ import annotations

import requests

from core.interfaces import Notifier


class DiscordNotifier(Notifier):
    """Discord WebhookにEmbed形式で通知送信"""

    def __init__(self, webhook_url: str) -> None:
        """初期化。

        Args:
            webhook_url: Discord Webhook URL

        Raises:
            ValueError: URLが空の場合
        """
        if not webhook_url:
            raise ValueError("Webhook URL is required for DiscordNotifier")
        self.webhook_url = webhook_url

    def send(self, title: str, message: str) -> None:
        """Discord webhookにEmbed形式で送信。

        Args:
            title: Embedタイトル
            message: Embed説明文

        Raises:
            ConnectionError: HTTPエラー時
        """
        payload = {
            "embeds": [
                {
                    "title": title,
                    "description": message,
                    "color": 0x00FF00,  # 緑
                }
            ]
        }

        try:
            resp = requests.post(
                self.webhook_url,
                json=payload,
                timeout=10,
            )
            if resp.status_code != 204:
                raise ConnectionError(
                    f"Discord notification failed: HTTP {resp.status_code} - {resp.text}"
                )
        except requests.exceptions.Timeout as e:
            raise ConnectionError(f"Discord notification timeout: {e}") from e
        except requests.exceptions.RequestException as e:
            raise ConnectionError(f"Discord notification failed: {e}") from e
