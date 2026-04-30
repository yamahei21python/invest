# 米国株版 実装計画

## 方針
- **同じリポジトリ** — `--market us/jp` で切替
- **Universe = 52週高安のみ** — 日本と同じフロー（Finviz → universe_us.csv）
- **既存コード極力流用** — I/F共通、データソースのみ差し替え

## データソース対比

| データ | 日本版 | 米国版 | 相違点 |
|---|---|---|---|
| 52週高安リスト | kabutan スクレイピング | **Finviz** スクレイピング | URL・HTML構造違い。I/F同じ |
| OHLCV | yfinance | **yfinance**（そのまま） | symbol体系: `7203.T` → `AAPL` |
| 指数 | yfinance `^N225` | **yfinance** `^GSPC` | `get_index()` の引数のみ |
| ボラティリティ | 日経公式CSV → `vi.py` | **yfinance** `^VIX` | `vi.py` 不要。`yahoo_index` に一本化 |
| Fundamentals | kabutan スクレイピング | **yfinance** `Ticker.info` | `sector`, `marketCap`, `earningsDates` |
| Earnings日 | kabutan | **yfinance** `Ticker.earnings_dates` | 四半期決算日リスト |

## Finviz スクレイピング仕様

### URL（検証済み）
- **高値**: `https://finviz.com/screener.ashx?v=111&s=ta_newhigh&f=sh_type_o&ft=4&o=-marketcap`
- **安値**: `https://finviz.com/screener.ashx?v=111&s=ta_newlow&f=sh_type_o&ft=4&o=-marketcap`
- **重要**: `s=` がsignal（high/low）。`f=` はfilterのみ。`f=ta_newhigh` は無視される
- **ETF除外**: `f=sh_type_o`（stocks only）
- **ページネーション**: `r=1` (1-20), `r=21` (21-40)... で巡回
- **ソート**: `o=-marketcap`（大型株優先）

### HTML構造（検証済み）
- テーブル: `<table class="styled-table-new is-rounded is-tabular-nums w-full screener_table">`
- `soup.find_all("table")[31]` で取得可能（class="screener_table" で検索推奨）
- 11列固定:

| index | ヘッダー | 例 |
|---|---|---|
| 0 | No. | 1 |
| 1 | Ticker | NVDA |
| 2 | Company | NVIDIA Corp |
| 3 | Sector | Technology |
| 4 | Industry | Semiconductors |
| 5 | Country | USA |
| 6 | Market Cap | 4872.64B |
| 7 | P/E | 40.91 |
| 8 | Price | 200.52 |
| 9 | Change | -4.17% |
| 10 | Volume | 112,189,074 |

- 1ページ20銘柄。最終ページは20未満
- ADR含む（SONY等）。ETF除外は `sh_type_o` で対応

### レート制限
- 公式記載なし。1.5秒間隔で安全（kabutanと同程度）
- Cloudflare対策不要（2026年5月時点）
- tenacity retry（既存）で429/500対応

### 取得結果（2026-05-01 検証）
- **HIGH**: 162銘柄（9ページ）
- **LOW**: 104銘柄（6ページ）
- HIGH/LOW で異なる銘柄リストを確認済み

### 出力I/F
```python
# kabutan と同じ I/F
get_new_high_stocks() -> pl.DataFrame  # symbol, name, sector, industry, country, market_cap, pe, price, change_pct, volume
get_new_low_stocks() -> pl.DataFrame
get_stocks(mode: str) -> pl.DataFrame  # "high" / "low" / "all"
```

### テストスクリプト
- `scripts/test_finviz.py` — スタンドアロン検証済み

## yfinance 米国株対応

### OHLCV（検証済み）
- 既存 `YahooFetcher.get_ohlcv()` をそのまま使用
- symbol体系: `7203.T` → `AAPL`（suffixなし）
- データ品質は日本株より高い（yfinance は米国株がメイン）

#### 検証結果（2026-05-01）

| テスト | 結果 | 詳細 |
|---|---|---|
| 個別OHLCV | ✅ | AAPL 332行, MSFT 332行（2025-01〜2026-04） |
| バッチ取得 | ✅ | 5銘柄×332行 = 1660行。Polars変換正常 |
| Backfill | ✅ | AAPL 1590行（2020-01〜2026-04）。年252日前後 |
| 指数 | ✅ | `^GSPC` / `^VIX` / `^IXIC` 全て正常 |

- **カラム**: `Date, Open, High, Low, Close, Volume, Dividends, Stock Splits`
  - Dividends/Splits含む → 既存 `select` でOHLCVのみ抽出（日本版と同じ）
- **timezone**: `-04:00` / `-05:00`（ET夏/冬時間） → `cast(pl.Date)` で日付のみ抽出
- **Backfill年別行数**: 2020:253, 2021:252, 2022:251, 2023:250, 2024:252, 2025:250, 2026:82

### 指数 + VIX
```python
# 日本版
fetcher.get_index(symbol="^N225")       # 日経平均
vi_fetcher.get_daily_vi()               # 日経VI

# 米国版（VI不要、yfinance一本化）
fetcher.get_index(symbol="^GSPC")       # S&P 500
fetcher.get_index(symbol="^VIX")        # CBOE VIX
```

### Fundamentals
```python
ticker = yf.Ticker("AAPL")
info = ticker.info
# info["sector"]           → "Technology"
# info["industry"]         → "Consumer Electronics"
# info["marketCap"]        → 4009243443200
# info["fiftyTwoWeekHigh"] → 288.62
# info["fiftyTwoWeekLow"]  → 193.25

# Earnings dates（lxml必要: uv add lxml）
ticker.earnings_dates
# → DataFrame: Earnings Date, EPS Estimate, Reported EPS, Surprise(%)
# AAPL例: 2026-04-30 16:00:00-04:00 | EPS Estimate=1.94 | Reported=NaN
```

### 検証結果（2026-05-01）
- `sector`, `industry`, `marketCap`, `fiftyTwoWeekHigh/Low` → 正常
- `earnings_dates` → `lxml` 必要（`uv add lxml` 済み）
- `^GSPC`, `^VIX`, `^IXIC` → 全て正常取得

### テストスクリプト
- `scripts/test_finviz.py` — 全検証済み
- 実行方法:
  - `python scripts/test_finviz.py` — 全テスト
  - `python scripts/test_finviz.py finviz` — Finviz 52週高安のみ
  - `python scripts/test_finviz.py ohlcv` — OHLCV + Backfillのみ
  - `python scripts/test_finviz.py fundamentals` — Fundamentalsのみ
  - `python scripts/test_finviz.py index` — 指数のみ

## ディレクトリ・ファイル構成

### 現在の構造（リファクタリング後）
```
invest/
├── cli/              # commands.py, config.py, data_prep.py, helpers.py, universe.py
├── config/           # settings.yaml, strategies/*.yaml, rules.md, universe.csv
├── core/             # interfaces.py, models.py, registry.py, config.py, exit_rules.py
├── data/             # kabutan.py, yahoo.py, vi.py, pipeline.py, calendar.py, store.py, universe.py
├── strategies/       # new_high.py, new_low.py, _template.py
├── backtest/         # engine.py, analyzer.py, optimizer.py, report.py
├── portfolio/        # database.py, position.py, tracker.py
├── notifier/         # base.py, discord.py
├── main.py           # CLI エントリーポイント（cli/ に委譲）
└── tests/            # 326 tests
```

#### cli/ 役割分担
| ファイル | 内容 |
|---|---|
| `commands.py` | 全サブコマンドハンドラ（cmd_fetch_data, cmd_daily, cmd_backtest 等） |
| `config.py` | `load_global_config()`, `load_strategy_config()`, `parse_range()` |
| `data_prep.py` | `filter_universe_by_source()`, `join_ohlcv_with_fundamentals()`, `prepare_daily_data()`, `split_per_symbol()` |
| `helpers.py` | `_today_str()`, `_kabutan_mode_to_strategy()`, `_kabutan_mode_label()` |
| `universe.py` | `_resolve_universe_path()`, `_ensure_existing_fundamentals()`, `_update_universe_from_kabutan()` |

#### data/universe.py（新規）
- `UniverseManager` クラス: universe.csv の読込・更新・保存を管理
- `UpdateResult` dataclass: 更新/追加/削除件数
- 純粋ロジック（printなし）。CLI表示は `cli/universe.py` が担当

### ストア構成
```
data/store/
├── jp/                              # 日本版（既存）
│   ├── yahoo_ohlcv.parquet
│   ├── yahoo_index.parquet
│   ├── vi_daily.parquet
│   ├── vi_monthly.parquet
│   └── kabutan_fundamentals.parquet
└── us/                              # 米国版（新規）
    ├── yahoo_ohlcv.parquet          # 銘柄OHLCV
    ├── yahoo_index.parquet          # ^GSPC + ^VIX
    └── yfinance_fundamentals.parquet # sector, marketCap, earnings
```

### Universe
```
config/
├── universe_jp.csv    # 日本版（既存 universe.csv をリネーム）
└── universe_us.csv    # 米国版（新規）
```

スキーマは同じ: `code,name,sector,source,added_at`
- `code`: `AAPL`, `MSFT` 等
- `source`: `"high"` / `"low"`

### 新規ファイル

| ファイル | 内容 |
|---|---|
| `data/finviz.py` | Finvizスクレイパー。kabutan.py と同じI/F |
| `strategies/us_new_high.py` | 米国版新高値戦略（`^GSPC`, `^VIX`） |
| `strategies/us_new_low.py` | 米国版新安値戦略 |
| `config/strategies/us_new_high.yaml` | 米国版設定 |
| `config/strategies/us_new_low.yaml` | 米国版設定 |
| `config/universe_us.csv` | 米国用universe |

### 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `main.py` | `--market us/jp` 追加。market別にcli/内でkabutan/finviz切替 |
| `cli/commands.py` | `cmd_fetch_data` でmarket別スクレイパー切替。`cmd_daily`/`cmd_backtest` でsymbol体系切替 |
| `cli/config.py` | market別設定読込対応 |
| `cli/data_prep.py` | market別symbol体系（`.T` suffix有無）対応 |
| `cli/helpers.py` | `_kabutan_mode_to_strategy` → market別戦略マッピング |
| `cli/universe.py` | `_update_universe_from_kabutan` → market別スクレイパー/CSVパス切替 |
| `data/universe.py` | `UniverseManager` → market別CSVパス・スクレイパー対応 |
| `data/store.py` | store_dir を `data/store/{market}` に |
| `data/yahoo.py` | market別symbol体系対応。fundamentals取得メソッド追加 |
| `data/pipeline.py` | market別ストアパス・universe切替 |
| `strategies/new_high.py` | 指数・VI参照をmarket別に |
| `config/universe.csv` → `config/universe_jp.csv` | リネーム |

## CLI

```bash
# 米国版
python main.py fetch-data --market us --type kabutan --kabutan-mode all
python main.py daily --market us --kabutan-mode high
python main.py backtest --market us --kabutan-mode high --start 2020-01-01
python main.py download-data --market us

# 日本版（デフォルト、後方互換）
python main.py fetch-data --type kabutan --kabutan-mode all
python main.py daily --kabutan-mode high
python main.py backtest --kabutan-mode high --start 2020-01-01
```

- `--market` 省略時は `jp`（後方互換）
- `--type kabutan` → market=us 時は finviz を呼ぶ

## GHA 連携

日本版の `.github/workflows/fetch-data.yml` を拡張:

```yaml
jobs:
  fetch-jp:
    # 既存の日本版ジョブ

  fetch-us:
    # 米国版ジョブ
    steps:
      - run: uv run python main.py fetch-data --market us --type kabutan --kabutan-mode all
      - run: |
          git add config/universe_us.csv
          git diff --cached --quiet || \
            git commit -m "chore: update universe_us.csv [skip ci]" && git push
      # Release: data/store/us/*.parquet
```

- 平日 16:30 JST（日本） + 06:00 JST（米国 = 前日 17:00 ET）で2回実行
- または1ジョブ内で `--market jp` → `--market us` を順次実行

## 実装フェーズ

### Phase 7.0: 基盤（market切替）
1. `data/store.py` — `store_dir` を `data/store/{market}` に変更
2. `config/universe.csv` → `config/universe_jp.csv` リネーム
3. `main.py` — `--market` 引数追加、デフォルト `jp`
4. `cli/commands.py` — `cmd_fetch_data` で `--market` 受取
5. `cli/helpers.py` — `_kabutan_mode_to_strategy` にmarket別マッピング追加
6. `cli/data_prep.py` — `join_ohlcv_with_fundamentals` のsymbol体系切替（`.T`有無）
7. 既存326テストが全て通ることを確認

### Phase 7.1: Finvizスクレイパー
1. `data/finviz.py` 新規 — kabutan.py と同じI/F（`get_stocks(mode)`）
2. テスト追加（HTML fixture でパース検証）
3. `data/universe.py` — `UniverseManager` にmarket別スクレイパー切替追加
4. `cli/universe.py` — `_update_universe_from_kabutan` でmarket別ディスパッチ
5. `cli/commands.py` — `--market us` 時に finviz を呼ぶように

### Phase 7.2: yfinance米国fundamentals
1. `data/yahoo.py` — `get_fundamentals_batch()` 追加（`Ticker.info` から取得）
2. テスト追加
3. VIX取得を `get_index("^VIX")` で対応（VI fetcher不要）

### Phase 7.3: 米国版戦略
1. `strategies/us_new_high.py` — `new_high.py` をベースに `^GSPC` / `^VIX` に変更
2. `config/strategies/us_new_high.yaml`
3. `config/strategies/us_new_low.yaml`
4. backtest動作確認

### Phase 7.4: GHA拡張
1. `.github/workflows/fetch-data.yml` に us ジョブ追加
2. Release に us/ のParquet追加

## リスク

| リスク | 対策 |
|---|---|
| Finviz HTML構造変更 | kabutan同様のリスク。テスト fixture で早期検出 |
| Finviz レート制限 | 1.5秒間隔 + tenacity retry（既存） |
| Finviz URLパラメータ | `s=` がsignal、`f=` はfilter。混同注意 |
| yfinance 一時ban | tenacity retry（既存）。米国株は日本株よりbanされにくい |
| VIX データ欠損 | yfinance `^VIX` は安定（CBOE公式データ） |
| store_dir変更の後方互換 | `--market` デフォルト `jp` で既存パスを維持 |
| lxml 依存追加 | earnings_dates取得に必要。`uv add lxml` 済み |
