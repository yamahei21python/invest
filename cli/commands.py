"""CLI コマンドハンドラ群。"""
from __future__ import annotations

import argparse
import datetime
import logging
import subprocess
import time
import sys
from pathlib import Path

import polars as pl

from cli.config import load_global_config, load_strategy_config, parse_range
from cli.data_prep import (
    filter_universe_by_source,
    join_ohlcv_with_fundamentals,
    prepare_daily_data,
    split_per_symbol,
)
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
    _update_universe,
    _update_universe_from_kabutan,
)
from core.registry import get_strategy, list_strategies
from strategies import load_all

logger = logging.getLogger(__name__)


def cmd_fetch_data(args: argparse.Namespace) -> None:
    """実データ取得・キャッシュ。

    DataStore に Parquet 保存 → 次回以降はキャッシュヒットで高速。
    """
    global_config = load_global_config()
    store_dir = global_config.get("global", {}).get("store_dir", "data/store")

    from data.store import DataStore

    store = DataStore(store_dir)

    data_cfg = global_config.get("data", {})
    end = args.end or _today_str()

    logger.info("=" * 50)
    logger.info("[fetch-data] Type=%s, Period=%s ~ %s", args.type, args.start, end)
    logger.info("[fetch-data] Store=%s", store_dir)
    logger.info("=" * 50)

    market = getattr(args, "market", "jp")
    suffix = _market_to_symbol_suffix(market)

    # --- 日経VI ---
    if args.type in ("vi", "all"):
        logger.info("--- VI (日経ボラティリティ指数) ---")
        from data.vi import NikkeiVIFetcher

        vi = NikkeiVIFetcher(store)

        daily = vi.get_daily_vi()
        if not daily.is_empty():
            logger.info(
                "  VI日次: %s rows (%s ~ %s)",
                len(daily), daily["Date"].min(), daily["Date"].max(),
            )
        else:
            logger.info("  VI日次: 取得失敗")

        monthly = vi.get_monthly_vi()
        if not monthly.is_empty():
            logger.info(
                "  VI月次: %s rows (%s ~ %s)",
                len(monthly), monthly["Date"].min(), monthly["Date"].max(),
            )
        else:
            logger.info("  VI月次: 取得失敗")

    # --- 日経平均 ---
    if args.type in ("index", "all"):
        logger.info("--- 日経平均 (^N225) ---")
        from data.yahoo import YahooFetcher

        yf = YahooFetcher(store, data_cfg)

        n225 = yf.get_index_by_range("^N225", args.start, end)
        if not n225.is_empty():
            logger.info(
                "  OHLCV: %s rows (%s ~ %s)",
                len(n225), n225["Date"].min(), n225["Date"].max(),
            )
        else:
            logger.info("  OHLCV: 取得失敗")

    # --- kabutan 新高値リスト → universe 追記 + fundamentals保存 ---
    if args.type in ("kabutan", "all"):
        kabutan_mode = getattr(args, "kabutan_mode", "high")
        logger.info(
            "--- kabutan %s更新銘柄 (%s) ---",
            _kabutan_mode_label(kabutan_mode), _today_str(),
        )
        from data.kabutan import KabutanScraper

        ks = KabutanScraper(store, data_cfg)

        stocks = ks.get_stocks(kabutan_mode)
        if not stocks.is_empty():
            logger.info("  取得: %s 銘柄", len(stocks))
            for row in stocks.head(10).iter_rows(named=True):
                pct = row.get("change_pct")
                pct_str = f" {pct:+.1f}%" if pct is not None else ""
                logger.info(
                    "  %s %s (%s) ¥%s%s",
                    row["code"], row["name"], row["market"], row["price"], pct_str,
                )
            if len(stocks) > 10:
                logger.info("  ... 他 %s 銘柄", len(stocks) - 10)
        else:
            logger.info(
                "  %s銘柄なし、または取得失敗",
                _kabutan_mode_label(kabutan_mode),
            )

        # universe 追記（リスト更新のみ、OHLCVは後でまとめて取得）
        _update_universe(store, global_config, mode=kabutan_mode, market=market)

    # --- ユニバース銘柄OHLCV ---
    if args.type in ("universe", "kabutan", "all"):
        logger.info("--- ユニバース銘柄 OHLCV (yfinance) ---")

        if args.symbols:
            symbols = [s.strip() for s in args.symbols.split(",")]
        else:
            universe_path = _market_to_universe_path(market)
            if not Path(universe_path).exists():
                logger.error("  ERROR: universe file not found: %s", universe_path)
                return
            # --type all 時は kabutan 追記後に再読込
            universe = pl.read_csv(
                universe_path,
                schema_overrides={"code": pl.String, "added_at": pl.String},
            )
            if universe.is_empty():
                logger.error("  ERROR: universe file is empty")
                return
            symbols = [f"{row['code']}{suffix}" for row in universe.iter_rows(named=True)]

        from data.yahoo import YahooFetcher

        yf = YahooFetcher(store, data_cfg)

        success = 0
        api_count = 0
        failed: list[str] = []
        start_dt = datetime.date.fromisoformat(args.start)
        for i, sym in enumerate(symbols):
            logger.info("[%d/%d] %s...", i + 1, len(symbols), sym)
            try:
                needs_api = yf._needs_backfill(sym, start_dt)
                df = yf.get_ohlcv(sym, args.start, end)
                if df.is_empty():
                    logger.info("✗ empty")
                    failed.append(sym)
                else:
                    if needs_api:
                        api_count += 1
                        logger.info("✓ API (%s rows)", len(df))
                    else:
                        logger.info("✓ cache (%s rows)", len(df))
                    success += 1
            except Exception as e:
                logger.info("✗ %s", e)
                failed.append(sym)
            time.sleep(data_cfg.get("request_interval", 1.5))

        logger.info(
            "  結果: %d/%d 成功 (API: %d, cache: %d)",
            success, len(symbols), api_count, success - api_count,
        )
        if failed:
            logger.info("  失敗: %s", failed)

    logger.info("[fetch-data] Done.")


def cmd_daily(args: argparse.Namespace) -> None:
    """日次ルーティン（本実装）。

    1. universe読込 → 2. OHLCV取得 → 3. fundamentals join
    4. pipeline.add_features → 5. should_trade
    6. generate_signals → 7. 本日シグナル表示
    """
    load_all()
    kabutan_mode = getattr(args, "kabutan_mode", "high")
    strategy_name_override = args.strategy or _kabutan_mode_to_strategy(kabutan_mode)
    logger.info("[daily] Loading strategy: %s", strategy_name_override)

    try:
        strategy_name, strategy_config = load_strategy_config(strategy_name_override)
    except FileNotFoundError as e:
        logger.error("ERROR: %s", e)
        sys.exit(1)

    global_config = load_global_config()
    store_dir = global_config.get("global", {}).get("store_dir", "data/store")
    market = getattr(args, "market", "jp")
    suffix = _market_to_symbol_suffix(market)

    from data.store import DataStore

    store = DataStore(store_dir)

    from data.pipeline import DataPipeline

    pipeline = DataPipeline()

    strategy = get_strategy(strategy_name, strategy_config)
    logger.info("[daily] Strategy loaded: %s", strategy_name)

    # 1. universe.csv 読込
    universe_path = _market_to_universe_path(market)
    if not Path(universe_path).exists():
        logger.error(
            "[daily] ERROR: %s not found. Run 'fetch-data --type universe' first.",
            universe_path,
        )
        return
    universe = pl.read_csv(
        universe_path, schema_overrides={"code": pl.String, "added_at": pl.String}
    )
    if universe.is_empty():
        logger.error("[daily] ERROR: universe.csv is empty.")
        return

    # source列フィルタ
    universe = filter_universe_by_source(universe, strategy_name, kabutan_mode)
    if universe.is_empty():
        source_val = "high" if strategy_name == "new_high" else "low"
        logger.warning("[daily] WARNING: source=%s の銘柄なし。", source_val)
        return

    symbols = [f"{row['code']}{suffix}" for row in universe.iter_rows(named=True)]
    codes = [row["code"] for row in universe.iter_rows(named=True)]
    name_map = {row["code"]: row["name"] for row in universe.iter_rows(named=True)}

    today = _today_str()
    # 400営業日分（約2年）→ 余裕を持って252 + buffer
    start = (datetime.date.today() - datetime.timedelta(days=500)).isoformat()

    # 2. OHLCV 一括取得 + fundamentals join
    df_joined = prepare_daily_data(store, symbols, codes, start, today, suffix=suffix)
    if df_joined.is_empty():
        logger.warning(
            "[daily] WARNING: No OHLCV data. Run 'fetch-data --type universe' first."
        )
        return

    # 4. pipeline 指標計算
    df_feat = pipeline.add_features(df_joined)

    # 5. 市場環境データ
    index_sym = _market_to_index_symbol(market)
    n225 = store.get_ohlcv_batch("yahoo_index", [index_sym], start, today)
    if n225.is_empty():
        logger.warning("[daily] WARNING: 指数データなし (%s)", index_sym)
        market_data = pl.DataFrame()
    else:
        market_data = pipeline.get_market_data(n225, start, today)

    # should_trade
    condition = strategy.should_trade(market_data)
    logger.info("[daily] Market condition: %s", condition.value)

    # 6. シグナル生成
    df_signals = strategy.generate_signals(df_feat)

    # 7. 本日シグナルフィルタ
    today_dt = datetime.date.fromisoformat(today)
    today_signals = df_signals.filter(
        (pl.col("Date") == today_dt) & (pl.col("signal") == True)  # noqa: E712
    )

    if today_signals.is_empty():
        logger.info("[daily] 本日シグナル: なし")
    else:
        logger.info("[daily] 本日シグナル: %s 銘柄", len(today_signals))
        logger.info("-" * 60)
        for row in today_signals.iter_rows(named=True):
            # 詳細情報を df_feat から取得
            detail = df_feat.filter(
                (pl.col("Date") == today_dt) & (pl.col("symbol") == row["symbol"])
            )
            if not detail.is_empty():
                r = detail.row(0, named=True)
                sym_code = r.get("code", "")
                name = name_map.get(sym_code, "")
                close = r.get("Close", 0.0)
                high_252 = r.get("high_252", 0.0)
                vol_ratio = r.get("Volume", 0) / max(r.get("vol_ma20", 1), 1)
                logger.info(
                    "  %s %s  Close=%.0f  252H=%.0f  VolRatio=%.1fx",
                    sym_code, name, close, high_252, vol_ratio,
                )
            else:
                sym = row["symbol"].replace(suffix, "")
                logger.info("  %s", sym)

    logger.info("[daily] Done.")


def cmd_backtest(args: argparse.Namespace) -> None:
    """バックテスト実行。"""
    from backtest.analyzer import BacktestAnalyzer
    from backtest.engine import BacktestEngine
    from data.pipeline import DataPipeline
    from data.store import DataStore

    load_all()
    kabutan_mode = getattr(args, "kabutan_mode", "high")
    strategy_name_override = args.strategy or _kabutan_mode_to_strategy(kabutan_mode)
    logger.info(
        "[backtest] Strategy: %s, Period: %s ~ %s",
        strategy_name_override, args.start, args.end,
    )

    try:
        strategy_name, strategy_config = load_strategy_config(strategy_name_override)
    except FileNotFoundError as e:
        logger.error("ERROR: %s", e)
        sys.exit(1)

    global_config = load_global_config()
    market = getattr(args, "market", "jp")
    suffix = _market_to_symbol_suffix(market)

    # universe.csv 読込
    universe_path = _market_to_universe_path(market)
    if not Path(universe_path).exists():
        logger.error("ERROR: Universe file not found: %s", universe_path)
        sys.exit(1)

    universe = pl.read_csv(
        universe_path, schema_overrides={"code": pl.String, "added_at": pl.String}
    )
    if universe.is_empty():
        logger.error("ERROR: Universe file is empty: %s", universe_path)
        sys.exit(1)

    # source列フィルタ
    universe = filter_universe_by_source(universe, strategy_name, kabutan_mode)
    if universe.is_empty():
        source_val = "high" if strategy_name == "new_high" else "low"
        logger.error("ERROR: source=%s の銘柄なし。", source_val)
        sys.exit(1)

    logger.info("[backtest] Universe: %s stocks", len(universe))

    strategy = get_strategy(strategy_name, strategy_config)
    pipeline = DataPipeline()
    engine = BacktestEngine(strategy, global_config, pipeline)

    # DataStore から実データ取得
    store_dir = global_config.get("global", {}).get("store_dir", "data/store")
    store = DataStore(store_dir)

    # fundamentals 初回初期化（ダミー値: market_cap=1兆, next_earnings_date=null）
    _ensure_existing_fundamentals(store, universe_path)

    # universe codes → yahoo symbols
    codes = universe["code"].to_list()
    symbols = [f"{c}{suffix}" for c in codes]

    # OHLCV 一括取得
    df_ohlcv = store.get_ohlcv_batch("yahoo", symbols, args.start, args.end)
    if df_ohlcv.is_empty():
        logger.error("[backtest] ERROR: No OHLCV data. Run fetch-data first.")
        return

    # fundamentals join
    codes_in_data = [
        s.replace(suffix, "") for s in df_ohlcv["symbol"].unique().to_list()
    ]
    df_joined = join_ohlcv_with_fundamentals(df_ohlcv, codes_in_data, store, suffix=suffix)

    # per-symbol dict に分割
    data = split_per_symbol(df_joined)
    logger.info("[backtest] Data symbols: %s", len(data))

    logger.info("[backtest] Running...")
    result = engine.run(data, args.start, args.end)

    if result.portfolio is None:
        logger.info("[backtest] No trades generated (no data available)")
        return

    analyzer = BacktestAnalyzer()
    report = analyzer.analyze(result)

    # KPIチェック
    targets = {
        "profit_factor": 2.0,
        "max_drawdown": -15.0,
        "win_rate": (40.0, 45.0),
        "payoff_ratio": 2.5,
    }
    kpi_results = analyzer.check_kpi(report, targets)

    logger.info("[backtest] Total Return: %.2f%%", report.total_return)
    logger.info("[backtest] Max DD: %.2f%%", report.max_drawdown)
    logger.info("[backtest] Sharpe: %.2f", report.sharpe_ratio)
    logger.info("[backtest] Win Rate: %.2f%%", report.win_rate)
    logger.info("[backtest] Profit Factor: %.2f", report.profit_factor)
    logger.info("[backtest] Trades: %s", report.total_trades)
    logger.info("[backtest] KPI: %s", kpi_results)

    output_path = (
        args.output
        or f"reports/backtest_{args.strategy}_{args.start}_{args.end}.html"
    )
    try:
        from backtest.report import ReportGenerator

        gen = ReportGenerator()
        gen.generate_html(report, result, output_path)
        logger.info("[backtest] Report saved: %s", output_path)
    except Exception as e:
        logger.info("[backtest] Report generation skipped: %s", e)

    logger.info("[backtest] Done.")


def cmd_optimize(args: argparse.Namespace) -> None:
    """パラメータ最適化。"""
    from backtest.optimizer import ParamOptimizer

    load_all()
    logger.info("[optimize] Strategy: %s", args.strategy)

    try:
        strategy_name, _ = load_strategy_config(args.strategy)
    except FileNotFoundError as e:
        logger.error("ERROR: %s", e)
        sys.exit(1)

    param_values = parse_range(args.range, args.step)
    param_grid = {args.param: param_values}
    logger.info("[optimize] Param: %s, Range: %s", args.param, param_values)

    optimizer = ParamOptimizer()
    result = optimizer.grid_search(
        get_strategy,
        {},
        {},
        param_grid,
    )

    if result.best_params:
        logger.info("[optimize] Best params: %s", result.best_params)
        for r in result.all_results[:5]:
            logger.info("  %s → %.4f", r["params"], r["metric"])
    else:
        logger.info("[optimize] No results")

    logger.info("[optimize] Done.")


def cmd_strategies(args: argparse.Namespace) -> None:
    """利用可能戦略一覧表示。"""
    load_all()
    available = list_strategies()
    if available:
        logger.info("Available strategies:")
        for s in available:
            logger.info("  - %s", s)
    else:
        logger.info("No strategies registered.")


def cmd_weekly_review(args: argparse.Namespace) -> None:
    """週次レビュー。"""
    from portfolio.database import PortfolioDB
    from portfolio.tracker import PnLTracker

    load_all()
    global_config = load_global_config()
    db_path = global_config.get("global", {}).get("db_path", "portfolio/invest.db")

    db = PortfolioDB(db_path)
    tracker = PnLTracker(db)
    report = tracker.generate_weekly_report()
    logger.info(report)


def cmd_portfolio(args: argparse.Namespace) -> None:
    """ポートフォリオ状況表示。"""
    from portfolio.database import PortfolioDB
    from portfolio.position import PositionManager

    load_all()
    global_config = load_global_config()
    db_path = global_config.get("global", {}).get("db_path", "portfolio/invest.db")

    db = PortfolioDB(db_path)
    manager = PositionManager(db, global_config)

    if args.action == "status":
        positions = db.get_open_positions()
        if not positions:
            logger.info("No open positions.")
            return

        logger.info("Open Positions (%s):", len(positions))
        logger.info("-" * 80)
        for p in positions:
            pnl_pct = (p.highest_price - p.entry_price) / p.entry_price * 100
            logger.info(
                "  %-10s %-12s Entry: %8.1f Qty: %-5d PnL: %+6.2f%% %s",
                p.symbol, p.sector, p.entry_price, p.quantity, pnl_pct,
                "HALF" if p.half_taken else "FULL",
            )

        exposure = manager.get_sector_exposure()
        if exposure:
            logger.info("")
            logger.info("Sector Exposure:")
            for sector, value in sorted(exposure.items(), key=lambda x: -x[1]):
                logger.info("  %s: %,.0f", sector, value)


def cmd_notify(args: argparse.Namespace) -> None:
    """通知テスト。"""
    from notifier.base import ConsoleNotifier

    load_all()
    notifier = ConsoleNotifier()

    if args.action == "test":
        notifier.send(
            "テスト通知",
            "これは invest システムからのテスト通知です。\n"
            "設定が正しく動作しています。",
        )
        logger.info("[notify] Test notification sent.")


def cmd_download_data(args: argparse.Namespace) -> None:
    """GitHub Release から最新Parquetデータをダウンロード."""
    import subprocess
    from pathlib import Path

    import polars as pl

    result = subprocess.run(
        ["gh", "release", "view", "data-latest", "--json", "tagName"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        logger.info("No data release found. Run fetch-data workflow first.")
        return

    data_dir = Path("data/store")
    data_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "gh", "release", "download", "data-latest",
        "--pattern", "*.parquet", "--dir", str(data_dir), "--clobber",
    ], check=True)

    for f in sorted(data_dir.glob("*.parquet")):
        df = pl.read_parquet(f)
        date_range = ""
        if "Date" in df.columns:
            dates = df["Date"]
            date_range = f" ({dates.min()} ~ {dates.max()})"
        logger.info("  %s: %s rows%s", f.name, f"{len(df):,}", date_range)


def cmd_download_data(args: argparse.Namespace) -> None:
    """GitHub Release から Parquet データをダウンロード。

    1. gh release view data-latest で存在確認
    2. gh release download data-latest で *.parquet を data/store にDL
    3. DL後、各Parquetの行数・期間をログ出力
    """
    global_config = load_global_config()
    store_dir = global_config.get("global", {}).get("store_dir", "data/store")
    store_path = Path(store_dir)
    store_path.mkdir(parents=True, exist_ok=True)

    # 1. Release存在確認
    result = subprocess.run(
        ["gh", "release", "view", "data-latest", "--json", "tagName"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        logger.info("No data release found")
        return

    tag = ""
    try:
        import json
        data = json.loads(result.stdout)
        tag = data.get("tagName", "unknown")
    except (json.JSONDecodeError, KeyError):
        tag = "unknown"

    logger.info("Found data release: %s", tag)

    # 2. ダウンロード
    dl_result = subprocess.run(
        [
            "gh", "release", "download", "data-latest",
            "--pattern", "*.parquet",
            "--dir", str(store_path),
            "--clobber",
        ],
        capture_output=True,
        text=True,
    )
    if dl_result.returncode != 0:
        logger.error("Download failed: %s", dl_result.stderr)
        return

    # 3. DL後Parquet情報ログ
    parquet_files = sorted(store_path.glob("*.parquet"))
    if not parquet_files:
        logger.info("No parquet files found after download")
        return

    logger.info("Downloaded %d parquet files:", len(parquet_files))
    for pf in parquet_files:
        try:
            df = pl.read_parquet(str(pf))
            date_min: str = ""
            date_max: str = ""
            if "Date" in df.columns:
                date_min = str(df["Date"].min())
                date_max = str(df["Date"].max())
            logger.info(
                "  %s: %d rows %s",
                pf.name, len(df),
                f"({date_min} ~ {date_max})" if date_min else "",
            )
        except Exception as e:
            logger.warning("  %s: read error (%s)", pf.name, e)

    logger.info("[download-data] Done.")
