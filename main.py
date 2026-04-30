"""main.py — CLI エントリーポイント

使用法:
    python main.py fetch-data --type universe    # 全銘柄OHLCV取得
    python main.py fetch-data --type index       # 日経平均取得
    python main.py fetch-data --type vi           # 日経VI取得
    python main.py fetch-data --type kabutan      # 52週高値リスト取得
    python main.py fetch-data --type all          # 全部
    python main.py fetch-data --type universe --symbols "7203.T,9984.T"  # 指定銘柄
    python main.py daily --strategy new_high      # 日次ルーティン
    python main.py backtest --strategy new_high --start 2020-01-01 --end 2025-06-01
    python main.py strategies
    python main.py weekly-review
    python main.py optimize --param entry.volume_multiplier --range 1.0-3.0
    python main.py portfolio status
    python main.py notify test
"""
from __future__ import annotations

import argparse
import datetime
import sys
from pathlib import Path

import polars as pl
import yaml

# === 実装本体は cli/ に分割 ===
from cli.config import load_global_config, load_strategy_config, parse_range
from cli.helpers import (
    _kabutan_mode_label,
    _kabutan_mode_to_strategy,
    _today_str,
    _market_to_universe_path,
    _market_to_symbol_suffix,
    _market_to_index_symbol,
)
from cli.universe import (
    _ensure_existing_fundamentals,
    _resolve_universe_path,
    _update_universe_from_kabutan,
)
from cli.commands import (
    cmd_daily,
    cmd_fetch_data,
    cmd_backtest,
    cmd_optimize,
    cmd_strategies,
    cmd_weekly_review,
    cmd_portfolio,
    cmd_notify,
    cmd_download_data,
)
from core.registry import get_strategy
from strategies import load_all

# === 後方互換 re-export（テスト用）===
__all__ = [
    # モジュール（テストが mock するため必須）
    "argparse",
    "datetime",
    "sys",
    "Path",
    "pl",
    "yaml",
    # config
    "load_global_config",
    "load_strategy_config",
    "parse_range",
    # helpers
    "_today_str",
    "_kabutan_mode_to_strategy",
    "_kabutan_mode_label",
    "_market_to_universe_path",
    "_market_to_symbol_suffix",
    "_market_to_index_symbol",
    # universe
    "_resolve_universe_path",
    "_ensure_existing_fundamentals",
    "_update_universe_from_kabutan",
    # commands
    "cmd_fetch_data",
    "cmd_download_data",
    "cmd_daily",
    "cmd_backtest",
    "cmd_optimize",
    "cmd_strategies",
    "cmd_weekly_review",
    "cmd_portfolio",
    "cmd_notify",
    "cmd_download_data",
]


# ============================================================
# CLI エントリーポイント
# ============================================================

def cli() -> None:
    """argparse ベースCLI。サブコマンドで分岐。"""
    parser = argparse.ArgumentParser(
        description="invest — アルゴリズム・トレードシステム",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # fetch-data
    p_fetch = sub.add_parser("fetch-data", help="実データ取得・キャッシュ")
    p_fetch.add_argument("--type", default="all",
                         choices=["universe", "index", "vi", "kabutan", "all"],
                         help="取得データ種別")
    p_fetch.add_argument("--kabutan-mode", default="high",
                         choices=["high", "low", "all"],
                         help="kabutan銘柄種別 (default: high)")
    p_fetch.add_argument("--market", default="jp",
                         choices=["us", "jp"],
                         help="市場 (default: jp)")
    p_fetch.add_argument("--start", default="2020-01-01", help="開始日")
    p_fetch.add_argument("--end", default=None, help="終了日（省略=今日）")
    p_fetch.add_argument("--symbols", default=None, help="カンマ区切り銘柄（universe時）")

    # daily
    p_daily = sub.add_parser("daily", help="日次ルーティン")
    p_daily.add_argument("--strategy", default=None,
                         help="戦略名 (省略時 --kabutan-mode から自動決定)")
    p_daily.add_argument("--kabutan-mode", default="high",
                         choices=["high", "low", "all"],
                         help="kabutan銘柄種別 (default: high)")
    p_daily.add_argument("--market", default="jp",
                         choices=["us", "jp"],
                         help="市場 (default: jp)")

    # backtest
    p_bt = sub.add_parser("backtest", help="バックテスト実行")
    p_bt.add_argument("--strategy", default=None,
                       help="戦略名 (省略時 --kabutan-mode から自動決定)")
    p_bt.add_argument("--kabutan-mode", default="high",
                       choices=["high", "low", "all"],
                       help="kabutan銘柄種別 (default: high)")
    p_bt.add_argument("--market", default="jp",
                       choices=["us", "jp"],
                       help="市場 (default: jp)")
    p_bt.add_argument("--start", default="2020-01-01")
    p_bt.add_argument("--end", default="2025-06-01")

    # optimize
    p_opt = sub.add_parser("optimize", help="パラメータ最適化")
    p_opt.add_argument("--strategy", default="new_high")
    p_opt.add_argument("--param", required=True, help="最適化パラメータパス")
    p_opt.add_argument("--range", required=True, help="探索範囲（例: 1.0-3.0）")
    p_opt.add_argument("--step", type=float, default=None, help="探索ステップ")

    # strategies
    sub.add_parser("strategies", help="利用可能戦略一覧")

    # weekly-review
    sub.add_parser("weekly-review", help="週次レビュー")

    # portfolio
    p_pf = sub.add_parser("portfolio", help="ポートフォリオ操作")
    p_pf.add_argument("action", choices=["status"], help="操作")

    # download-data
    p_dl = sub.add_parser("download-data", help="GitHub ReleaseからParquetデータDL")
    p_dl.add_argument("--tag", default="data-latest", help="Release tag (default: data-latest)")

    # notify
    p_notify = sub.add_parser("notify", help="通知テスト")
    p_notify.add_argument("action", choices=["test"], help="通知アクション")

    # download-data
    if "download-data" not in sub.choices:
        sub.add_parser("download-data", help="GitHub Release からParquetデータをダウンロード")

    args = parser.parse_args()

    # コマンドディスパッチ
    cmd_map = {
        "fetch-data": cmd_fetch_data,
        "download-data": cmd_download_data,
        "daily": cmd_daily,
        "backtest": cmd_backtest,
        "optimize": cmd_optimize,
        "strategies": cmd_strategies,
        "weekly-review": cmd_weekly_review,
        "portfolio": cmd_portfolio,
        "notify": cmd_notify,
        "download-data": cmd_download_data,
    }

    handler = cmd_map.get(args.command)
    if handler is None:
        parser.print_help()
        sys.exit(1)

    handler(args)


if __name__ == "__main__":
    cli()
