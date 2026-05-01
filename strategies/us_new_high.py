"""us_new_high — 後方互換 re-export.

実装は strategies.new_high.USNewHighStrategy に統合済み。
テスト等の import 互換性のため維持。
"""
from strategies.new_high import USNewHighStrategy  # noqa: F401

__all__ = ["USNewHighStrategy"]
