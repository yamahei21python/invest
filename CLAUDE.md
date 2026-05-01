# invest — アルゴリズム・トレードシステム

プラグイン型投資システム。Polars基盤。BTは自前イベント駆動シミュレーター（`exit_rules.py` 直接適用）。
**設計書**: [`docs/design.md`](docs/design.md) / **履歴**: [`docs/changelog.md`](docs/changelog.md)

## ディレクトリ構造（Fat Strategy パターン）
```
invest/
├── .github/workflows/ # fetch-data.yml（JP + US 日次取得）
├── cli/              # commands.py, config.py, data_prep.py, helpers.py, universe.py
├── config/           # settings.yaml, strategies/*.yaml, rules.md, universe.csv, universe_us.csv
├── core/             # interfaces.py, models.py, registry.py, config.py, exit_rules.py
├── data/             # kabutan.py, finviz.py, yahoo.py, vi.py, pipeline.py, calendar.py, store.py, universe.py
├── strategies/       # new_high.py, us_new_high.py
├── backtest/         # engine.py, simulator.py, analyzer.py, optimizer.py, report.py
├── portfolio/        # database.py, position.py, tracker.py
├── notifier/         # base.py, discord.py
├── main.py           # CLI エントリーポイント（cli/ に委譲）
└── tests/            # 400+ tests
```

## 開発規約
- **型ヒント**: 全関数。mypy strict 準拠。
- **Docstring**: Google Style。
- **エラー**: HTTP 429/500 → `tenacity` (`stop_after_attempt(5)`, `wait_exponential(min=2, max=30)`)。
- **純粋関数**: 判定ロジックは副作用なし。

### Strategy プラグイン
`core.interfaces.Strategy` 継承。4メソッド実装:
1. **`generate_signals(df) -> pl.DataFrame`** — ベクター演算必須。"Date"+"symbol"+"signal"(bool)
2. **`check_exits(positions, market_data) -> list[ExitSignal]`** — BT/実運用 共通（`exit_rules.py`）
3. **`should_trade(market_data) -> MarketCondition`** — GREEN/RED判定
4. **`calculate_size(capital, entry_price, stop_loss) -> int`** — 2%リスクルール優先

```bash
cp strategies/_template.py strategies/my_strategy.py
cp config/strategies/new_high.yaml config/strategies/my_strategy.yaml
```

## データ基盤
- **Polars** メイン。`.to_pandas()` は analyzer/trades 出力のみ。
- **DataStore**: 中央Parquetストア。API→不足分追記。BT時: `get_ohlcv_batch()` 1回読込。
- **`--market jp/us`** で日本/米国切替（デフォルト `jp`、後方互換）

### 日本版（market=jp）
- **kabutan**: 52週高値/安値リスト→universe.csv追記。OHLCV不取得。
  - プライム市場限定。ページネーション巡回。ETF除外。
- **yfinance**: 全銘柄OHLCV + 指標計算。symbol: `{code}.T`
- **vi.py**: 日経VI（日次/月次）

### 米国版（market=us）
- **Finviz**: 52週高値/安値リスト→universe_us.csv追記。`s=ta_newhigh/ta_newlow`
  - ETF除外: `f=sh_type_o`。1ページ20銘柄。MarketCap降順。
- **yfinance**: 全銘柄OHLCV + fundamentals（`Ticker.info` → sector, marketCap, earnings）
  - symbol: ドットなし（`AAPL`, `MSFT`）
- **指数**: `^GSPC`（S&P 500）, `^VIX`（CBOE VIX）— vi.py不要

### universe.csv スキーマ
```
code,name,sector,source,added_at
```
- `source`: `"high"` / `"low"` — どちらのリストから追加されたか
- daily/backtest でsourceフィルタ → 対応戦略のみにsignal計算

### DataFrame スキーマ（Polars）
- **OHLCV**: `Date`(Date), `symbol`(String), `Open/High/Low/Close/Volume`(Float64)
- **add_features()**: `high_252`(rolling_max(252).over("symbol").shift(1)), `vol_ma20`, `is_new_high`
- **generate_signals()参照**: `market_cap`, `next_earnings_date`, `sector`
- **get_market_data()**: `Close`（日経平均 or S&P 500）, `VI_Close`, `HV20`
- **fundamentals.parquet**: `symbol, sector, market_cap, next_earnings_date, fetched_at`

### ルックアヘッド防止
- `high_252`, `vol_ma20`: `shift(1)` で当日除外
- signal → 翌日Open執行（`execution: "next_open"`）

## バックテスト（EventSimulator）
- **`backtest/simulator.py`**: 日次イベント駆動。`exit_rules.py` を直接適用。
- **BT = 実運用の完全一致**: 半分利確、トレーリング、ストップ安スキップ、決算跨ぎ全て再現。
- **`should_trade()`**: 日次で市場環境判定。RED時はエントリー不可（exitは処理）。
- **ポジション管理**: `max_positions: 5`, `max_sector_pct: 30%`, `calculate_size()` 使用。
- **後方互換**: `BacktestEngine(use_simulator=False)` で vectorbt `from_signals()` 使用可。
- **`analyzer.py`**: `portfolio=None` 時は `trades` + `equity_curve` から直接指標計算。

## DB（portfolio/database.py）
SQLite WAL。3テーブル: positions, trades, daily_pnl。
`PRAGMA user_version` でスキーマ管理。`CREATE TABLE IF NOT EXISTS` 冪等。

## 技術スタック
Python 3.12 / uv / Polars / yfinance / vectorbt（後方互換） / plotly / SQLite / Parquet / Discord webhook

## CLI
```bash
python main.py fetch-data --type all|universe|index|vi|kabutan
python main.py fetch-data --type kabutan --kabutan-mode high|low|all
python main.py fetch-data --market us --type kabutan --kabutan-mode all
python main.py daily --strategy new_high               # --strategy省略時 --kabutan-modeから自動決定
python main.py daily --kabutan-mode low                    # new_low戦略で実行
python main.py daily --market us --strategy us_new_high
python main.py backtest --kabutan-mode high --start 2020-01-01 --end 2025-06-01
python main.py backtest --market us --strategy us_new_high --start 2020-01-01
python main.py optimize --param entry.volume_multiplier --range 1.0-3.0
python main.py portfolio status
python main.py download-data                       # GitHub Release からParquet DL
python main.py download-data --market us
python main.py strategies|weekly-review|notify test
```

## 注意点
- 優先度: 損切り > 利確/トレーリング > 決算跨ぎ > タイムストップ
- トレーリング: +20%到達→半分利確→残りtrail（`trailing_stop_range: [5.0, 10.0]`）
- ストップ安スキップ: `stop_loss_hit` → 翌日寄付成行
- 決算跨ぎ: 保有中で決算前日、含み益<10%→全決済
- 2%リスクルール → ポジションサイズ最優先
- `time_stop_bdays: 42`（営業日）/ `time_stop_days: 60`（暦日、BT用）
- `earnings_buffer_days: 7`（暦日）
- daily/backtest 同一パス: Parquet → pipeline → generate_signals
- `generate_signals` 条件: `is_new_high` + 陽線 + 出来高 + `price_change_min_pct` + `max_distance_from_breakout_pct` + `market_cap` + `earnings_buffer`

## KPIターゲット
| 指標 | 目標 |
|---|---|
| PF | ≥ 2.0 |
| Max DD | ≤ -15.0% |
| Win Rate | 40〜45% |
| Payoff Ratio | ≥ 2.5 |
