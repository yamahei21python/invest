"""Phase 5: notifier/base.py テスト"""
from __future__ import annotations

from notifier.base import ConsoleNotifier


class TestConsoleNotifier:
    def test_send(self, capsys):
        notifier = ConsoleNotifier()
        notifier.send("Test Title", "Test message body")
        captured = capsys.readouterr()
        assert "Test Title" in captured.out
        assert "Test message body" in captured.out

    def test_send_empty(self, capsys):
        notifier = ConsoleNotifier()
        notifier.send("", "")
        captured = capsys.readouterr()
        assert captured.out is not None

    def test_send_unicode(self, capsys):
        notifier = ConsoleNotifier()
        notifier.send("日本語タイトル", "日本語メッセージ ★")
        captured = capsys.readouterr()
        assert "日本語" in captured.out
        assert "★" in captured.out
