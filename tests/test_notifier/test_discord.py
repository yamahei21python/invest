"""Phase 5: notifier/discord.py テスト"""
from __future__ import annotations

from unittest.mock import patch

import pytest
import requests

from notifier.discord import DiscordNotifier


class TestDiscordNotifier:
    def test_init_with_url(self):
        n = DiscordNotifier("https://discord.com/api/webhooks/test")
        assert n.webhook_url == "https://discord.com/api/webhooks/test"

    def test_init_empty_url(self):
        with pytest.raises(ValueError, match="Webhook URL is required"):
            DiscordNotifier("")

    @patch("notifier.discord.requests.post")
    def test_send_success(self, mock_post):
        mock_post.return_value.status_code = 204
        n = DiscordNotifier("https://discord.com/api/webhooks/test")
        n.send("Test Title", "Test message")

        mock_post.assert_called_once()
        call_args = mock_post.call_args[1]
        assert "embeds" in call_args["json"]
        assert call_args["json"]["embeds"][0]["title"] == "Test Title"

    @patch("notifier.discord.requests.post")
    def test_send_failure(self, mock_post):
        mock_post.return_value.status_code = 400
        mock_post.return_value.text = "Bad Request"
        n = DiscordNotifier("https://discord.com/api/webhooks/test")
        with pytest.raises(ConnectionError, match="Discord notification failed"):
            n.send("Test", "Test")

    @patch("notifier.discord.requests.post")
    def test_send_timeout(self, mock_post):
        mock_post.side_effect = requests.exceptions.Timeout("timeout")
        n = DiscordNotifier("https://discord.com/api/webhooks/test")
        with pytest.raises(ConnectionError, match="timeout"):
            n.send("Test", "Test")
