# kabutan再定義 + daily本実装 詳細設計

> ✅ **実装完了 (2026-04-30)** — 全変更ファイル実装済・全テスト通過。

> `main.py`・`data/kabutan.py` の変更仕様。データフロー・メソッド定義・エラーハンドリングを網羅。

---

## 1. 背景と目的

### 問題
- kabutan を新高値シグナル生成の一次フィルターとして使っていたが、`is_new_high` は既に OHLCV + pipeline で計算可能
- kabutan HTML スクレイピングは構造変更リスクがある
- daily と backtest でデータパスが異なり、判定ロジックに乖離リスク

### 解決策
- **シグナル生成**: Parquet + pipeline に統一（daily/backtest 同一パス）
- **kabutan の新役割**: 新高値更新銘柄リスト → universe.csv に追記（ウォッチ銘柄拡張）
- **universe 自動管理**: 500銘柄上限 + LRU削除（added_at 基準）

---

## 2. データフロー比較

### Before（旧）

```
kabutan → 52週高値リスト → 一次フィルター → yfinance OHLCV → strategy (daily)
                                              ↓
                                   universe.csv → yfinance OHLCV → strategy (backtest)
                                              ※ daily/backtest でデータパス不一致
```

### After（新）

```
kabutan → 新高値リスト → universe.csv 追記（コードのみ）
                         ↓
universe.csv → DataStore.parquet → pipeline → strategy（daily/backtest 同一パス）
                                              ↓
                                    fundamentals.parquet ─→ left_join
```

---

## 3. ファイル変更仕様

### 3.0 事前発見ギャップ（既存コード確認で判明）

> 実装前に以下の不足を特定。本設計に反映済み。

| # | ギャップ | 対応 |
|---|----------|------|
| G1 | `DataStore` に一括fundamentals取得メソッドなし | → `get_fundamentals_batch()` 追加（§3.6） |
| G2 | `pipeline.add_features()` はjoin非対応 | → joinは `main.py` で処理。pipelineは指標計算に特化（§3.4） |
| G3 | `cmd_daily` がスタブ（config読込のみ） | → 本実装（§3.4） |
| G4 | `cmd_fetch_data --type kabutan` がread-only | → universe追記ロジック追加（§3.3） |
| G5 | universe.csv に `added_at` 列なし | → マイグレーション（§3.1） |
| G6 | fundamentals.parquet 初期化ロジックなし | → `_ensure_existing_fundamentals()` 追加（§3.7） |
| G7 | 新規追加コードのOHLCV自動取得なし | → kabutan追記内で `yfinance.get_ohlcv()` 実行 |
| G8 | 上限500がハードコード | → `settings.yaml` に `max_universe_size` 追加（§3.8） |
| G9 | symbol join不一致（OHLCV="7203.T", fundamentals="7203"） | → `code` 列追加でjoin（§3.4, §4.3） |
| G10 | `_read` がprivate method → main.pyから呼べない | → `has_fundamentals()` 追加（§3.6） |
| G11 | `_ensure_existing_fundamentals` vs `_init_existing_fundamentals` 命名不一致 | → `_ensure` に統一（§6） |

### 3.1 `config/universe.csv` — スキーマ変更

#### 旧スキーマ
```csv
code,name,sector
```

#### 新スキーマ
```csv
code,name,sector,added_at
```

| 列 | 型 | 説明 |
|------|------|------|
| code | String | 4桁証券コード |
| name | String | 銘柄名 |
| sector | String | 業種 |
| added_at | Date (YYYY-MM-DD) | 最後に新高値を確認した日 |

#### 初期化
- 既存29銘柄は `added_at = 初回実行日` で埋める

### 3.2 `data/kabutan.py` — メソッド追加

#### `get_new_candidates(existing_codes: set[str]) -> pl.DataFrame`

```python
def get_new_candidates(self, existing_codes: set[str]) -> pl.DataFrame:
    """新高値リストから未登録銘柄を抽出（fundamentals込）。

    処理:
        1. self.get_new_high_stocks() 呼出
        2. existing_codes にない code のみフィルタ
        3. 各候補の fundamentals を取得（sector, market_cap, next_earnings_date）
        4. code, name, sector, market_cap, next_earnings_date の DataFrame を返す

    Args:
        existing_codes: 既存 universe の code 集合

    Returns:
        未登録銘柄の DataFrame（空の場合は空 DataFrame）

    Notes:
        - 各候補につき 1回 kabutan リクエスト（1.5s 間隔）
        - fundamentals 取得失敗は sector="不明" で代替
    """
```

#### `add_to_universe()`

※ メソッドではなく、`main.py:cmd_fetch_data` 内でロジック直書き。

### 3.3 `main.py:cmd_fetch_data` — kabutan 追記ロジック

#### 入口

```python
# --type kabutan または --type all で発動
if args.type in ("kabutan", "all"):
    _update_universe_from_kabutan(store, global_config)
```

#### `_update_universe_from_kabutan(store, config)`

```python
def _update_universe_from_kabutan(store: DataStore, config: dict) -> None:
    """kabutan新高値リストから universe.csv を更新。

    universeパス解決（優先順）:
        1. config["global"]["universe_path"]（明示設定）
        2. config["backtest"]["universe"]（settings.yaml）
        3. "config/universe.csv"（デフォルト）

    処理:
        1. kabutan スカイパー初期化 → get_new_high_stocks()
           → 空ならスキップ（非取引時間）
        2. universe.csv 読込（Polars）
        3. 新高値リスト全コードの added_at = today に統一:
           a. 既存コード → added_at 更新
           b. 未登録コード → kabutan.get_fundamentals() で sector 取得 → 行追加
              → fundamentals.parquet に保存
              → yfinance で OHLCV 取得
        4. len > 500 → added_at 昇順で超過分削除
        5. universe.csv 書戻し（Polars.write_csv()）
        6. 結果表示: 追加数 / 更新数 / 削除数
    """
```

#### 重要: `--type all` の実行順

> kabutan を universe OHLCV の前に実行。kabutan で新規コードを追加した後、universe.csv を再読込して新規コードも含めた全OHLCVを取得する。

```
現在（VI→index→kabutan→universe）:
  kabutan は read-only → universe 追記なし
  新規コードの OHLCV は取得されない

変更後（VI→index→kabutan→universe）:
  kabutan で universe.csv 追記 + fundamentals保存
  → universe.csv 再読込（新規コード含む）
  → 全銘柄の OHLCV 一括取得
```

```python
if args.type == "all":
    # 1. vi ← 既存
    # 2. index ← 既存
    # 3. kabutan ← 新規（universe 追記 + fundamentals保存 + 新規コードOHLCV）
    _update_universe_from_kabutan(store, global_config)
    # 4. universe OHLCV ← 拡張（kabutan追記後のuniverse.csv再読込）
    #    universe.csv を再読込 → 新規コード含む全OHLCVを yfinance で取得
```

### 3.4 `main.py:cmd_daily` — 本実装

> **重要な設計判断**: fundamentals join は `pipeline.add_features()` 内では行わない。
> `add_features()` は rolling window 指標計算に特化。
> join は `main.py:cmd_daily` 内で OHLCV 取得直後に実行する（関心分離）。

#### 疑似コード

```python
def cmd_daily(args: argparse.Namespace) -> None:
    """日次ルーティン（実運用）。

    1. universe.csv 読込 → symbols（code + ".T"）
    2. DataStore から OHLCV 一括取得（today-400d ~ today）
       → df_ohlcv (Date, symbol, Open, High, Low, Close, Volume)

    3. fundamentals join（main.py で処理。pipeline 非依存）
       # ★ symbol 不一致対策: OHLCV="7203.T" → fundamentals="7203"
       df_ohlcv = df_ohlcv.with_columns(
           pl.col("symbol").str.replace(r"\.T$", "").alias("code")
       )
       codes = list(df_ohlcv["code"].unique())
       df_fund = store.get_fundamentals_batch(codes)
       df_joined = df_ohlcv.join(df_fund, left_on="code", right_on="symbol", how="left")
       # ↑ market_cap, sector, next_earnings_date 列が追加

    4. pipeline.add_features(df_joined) → is_new_high 計算
       # ↑ pipeline は rolling 指標のみ。fundamentals 列は素通し

    5. 市場環境データ構築（^N225 + VI）
       n225 = store.get_ohlcv_batch("yahoo_index", ["^N225"], start, today)
       market_data = pipeline.get_market_data(n225, start, today)

    6. strategy.should_trade(market_data) → MarketCondition

    7. strategy.generate_signals(df_joined) → 全期間シグナル
       # ↑ market_cap, next_earnings_date は既に join 済み

    8. 本日（today）の signal=True 銘柄をフィルタ

    9. 表示:
       - 市場状態（GREEN/RED）
       - シグナル数（本日）
       - 銘柄詳細: コード・銘柄名・終値・新高値乖離率・出来高倍率
    """
```

#### 引数/戻り値

| 項目 | 値 |
|------|------|
| 入力 | `args.strategy`（戦略名） |
| 設定読込 | `load_strategy_config()`, `load_global_config()` |
| データ取得元 | DataStore（Parquet） |
| DB 書込 | なし（daily は参照のみ。portfolio更新は別ルート） |
| 戻り値 | なし（print 表示） |

#### 特記事項

- DataStore にデータ不足（未 fetch）の場合 → warning 表示して終了
  ```python
  if df_cohd.is_empty():
      print("[daily] WARNING: No OHLCV data. Run 'fetch-data --type universe' first.")
      return
  ```
- fundamentals.parquet が存在しない場合 → `fill_null` で market_cap フィルタを実質スキップ（警告表示）

---

### 3.5 `data/store.py` — メソッド追加（fundamentals batch）

#### `get_fundamentals_batch(symbols: list[str]) -> pl.DataFrame`

```python
def get_fundamentals_batch(self, symbols: list[str]) -> pl.DataFrame:
    """複数銘柄のfundamentalsを一括取得（left_join用）。

    Args:
        symbols: 銘柄コードリスト（例: ["7203", "9984"]）

    Returns:
        symbol, sector, market_cap, next_earnings_date の DataFrame
        該当なしの場合は空 DataFrame（join時に fill_null で通過）

    Notes:
        - DataFrame で返すことで `df_ohlcv.join(df_fund, on="symbol", how="left")` に対応
    """
```

#### 内部実装

```python
def get_fundamentals_batch(self, symbols: list[str]) -> pl.DataFrame:
    df = self._read("fundamentals")
    if df.is_empty():
        return pl.DataFrame()
    return df.filter(pl.col("symbol").is_in(symbols))
```

#### `has_fundamentals() -> bool`

> `main.py` から `_read`（private）を直接呼ばないための public wrapper。

```python
def has_fundamentals(self) -> bool:
    """fundamentals.parquet が存在し、空でないか判定。

    Returns:
        データ存在時 True
    """
    df = self._read("fundamentals")
    return not df.is_empty()
```

### 3.6 `settings.yaml` — 変更

```yaml
# 追加（data セクション内）
data:
  # ... 既存設定 ...
  max_universe_size: 500  # ← 追加: universe.csv 上限
```

### 3.7 `_ensure_existing_fundamentals()` — 既存29銘柄初期化

※ §6 に詳細。`main.py` 起動時に `store.has_fundamentals() == False` なら自動実行。

### 3.8 `main.py:cmd_fetch_data` — universe OHLCV 拡張

> `--type all` 時、kabutan追記後に universe.csv を**再読込**して新規コードを含む全OHLCVを取得する。

```python
# 既存の universe OHLCV ループより前で再読込
if args.type in ("universe", "all"):
    # kabutan 追記後に universe を再読込（--type all 時）
    if args.type == "all":
        universe = pl.read_csv(universe_path)
        symbols = [f"{row['code']}.T" for row in universe.iter_rows(named=True)]
```

---

## 4. データ構造定義

### 4.1 universe.csv（新スキーマ）

| 列 | 型 | 制約 | 説明 |
|------|------|------|------|
| code | String(4) | PK, NOT NULL | 証券コード（例: 7203） |
| name | String | NOT NULL | 銘柄名 |
| sector | String | NOT NULL | 業種 |
| added_at | Date | NOT NULL | 最後に新高値を確認した日（YYYY-MM-DD） |

### 4.2 fundamentals.parquet（DataStore管理）

| 列 | 型 | 制約 | 説明 |
|------|------|------|------|
| symbol | String | PK | 証券コード（例: 7203） |
| sector | String | nullable | 業種 |
| market_cap | Float64 | nullable | 時価総額（円） |
| next_earnings_date | Date | nullable | 次回決算発表予定日 |
| fetched_at | Date | NOT NULL | 取得日 |

#### 初期化（既存29銘柄）

| 列 | 値 |
|------|------|
| market_cap | `1_000_000_000_000`（1兆円） |
| sector | universe.csv の既存値 |
| next_earnings_date | `null` |
| fetched_at | 初回実行日 |

#### 初期化処理（1回のみ）

```python
def _ensure_existing_fundamentals(store: DataStore, universe_path: str) -> bool:
    """既存29銘柄の fundamentals.parquet を初回のみ初期化。

    判定: has_fundamentals() == False → 初期化実行
    処理: universe.csv から code, sector 読込 → ダミー値で DataFrame 作成 → save_fundamentals()

    Returns:
        初期化実施なら True、既に存在すれば False
    """
```

### 4.3 cmd_daily 内部 DataFrame フロー

```
universe.csv
  → ["code"] → symbols = ["code.T" for code in df["code"]]
  → DataStore.get_ohlcv_batch("yahoo", symbols, start, end)
  → df_ohlcv (Date, symbol, Open, High, Low, Close, Volume)

      │ 0. symbol 正規化（.T 除去）
      ├─ df_ohlcv.with_columns(
      │     pl.col("symbol").str.replace(r"\.T$", "").alias("code")
      │   )
      │
      │ 1. fundamentals join（main.py）
      ├─ DataStore.get_fundamentals_batch(codes)
      │  → df_fund (symbol, sector, market_cap, next_earnings_date)
      │  → df_joined = df_ohlcv.join(df_fund, left_on="code", right_on="symbol", how="left")
      │  # ↑ ★ "7203.T" と "7203" の不一致を code 列で解決
      │
      │ 2. pipeline（指標計算のみ）
      ├─ pipeline.add_features(df_joined)
      │  → df_feat (Date, symbol, ..., high_252, vol_ma20, is_new_high,
      │              market_cap, sector, next_earnings_date)  ← 素通し
      │
      │ 3. strategy
      └─ strategy.generate_signals(df_feat)
          → df_signals (Date, symbol, signal)

      filter: Date == today AND signal == True
          → 表示
```

> **注意**: `left_join` の結果、fundamentals 未登録銘柄の `market_cap` は `null`。
> `generate_signals()` 内で `fill_null(999_999_999_999)` によりフィルタ通過。

---

## 5. 上限500 + LRU削除 詳細

### 5.1 更新処理

```python
today_str = datetime.date.today().isoformat()

# 1. kabutan新高値リストの全コード（既存・新規含む）
all_new_high_codes = set(kabutan_codes)

# 2. universe の added_at を一括更新
universe = universe.with_columns(
    pl.when(pl.col("code").is_in(all_new_high_codes))
    .then(pl.lit(today_str))
    .otherwise(pl.col("added_at"))
    .alias("added_at")
)

# 3. 未登録コード → 新規行追加
new_codes = all_new_high_codes - existing_codes
for code in new_codes:  # ← ループで追加
    row = pl.DataFrame({"code": [code], "name": [...], "sector": [...], "added_at": [today_str]})
    universe = pl.concat([universe, row])
```

### 5.2 削除処理

```python
MAX_UNIVERSE = 500

if len(universe) > MAX_UNIVERSE:
    n_remove = len(universe) - MAX_UNIVERSE
    # added_at 昇順で古いものを削除
    universe = universe.sort("added_at").slice(n_remove)
    # ↑ 最も古い n_remove 行を先頭から削除（slice は skip）
```

### 5.3 削除されない条件

- 直近で新高値を出した銘柄（added_at = today）は最優先で保持
- 長期間新高値が出ていない銘柄から順に脱落

---

## 6. `_ensure_existing_fundamentals()` — 既存29銘柄初期化

### 初期化トリガー

`main.py` 起動時、`store.has_fundamentals() == False` なら自動実行。

```python
def _ensure_existing_fundamentals(store: DataStore, universe_path: str) -> None:
    """既存29銘柄の fundamentals を初回のみ初期化。

    Args:
        store: DataStore インスタンス
        universe_path: universe.csv のパス（code, sector 読込用）

    Notes:
        - 既に fundamentals.parquet が存在する場合は何もしない
        - market_cap はダミー値 1兆円（generate_signals の fill_null 回避用）
        - next_earnings_date は null（フィルタ実質無効）
    """
    if store.has_fundamentals():
        return  # 既に初期化済み
    # ... ダミーデータ生成・保存
```

### ダミーデータ生成

```python
import polars as pl
import datetime

today = datetime.date.today()

# universe.csv から既存sector読込
universe = pl.read_csv("config/universe.csv")
records = [
    {"symbol": row["code"], "sector": row["sector"],
     "market_cap": 1_000_000_000_000,
     "next_earnings_date": None,
     "fetched_at": today}
    for row in universe.iter_rows(named=True)
]
df = pl.DataFrame(records)
store.save_fundamentals(df)
```

---

## 7. エラーハンドリング

| 状況 | 挙動 |
|------|------|
| kabutan 空リスト（非取引時間） | "新高値銘柄なし" 表示 + スキップ |
| kabutan HTTP 429/500 | tenacity リトライ（5回, exp backoff）→ 全失敗時は警告 + スキップ |
| fundamentals 取得失敗（個別銘柄） | sector="不明", market_cap=null で保存（後続フィルタは fill_null で通過） |
| yfinance 空データ（新規追加コード） | warning 出力 + スキップ（universe には追加済み） |
| universe.csv 不存在 | FileNotFoundError → 初回は空ファイル作成 |
| DataStore に OHLCV 不足（daily） | "[daily] データ不足。run fetch-data first" 警告 + 終了 |
| fundamentals.parquet 不存在（daily） | "[daily] fundamentals 未取得。market_cap フィルタ無効" 警告 + 継続 |

---

## 8. テスト方針

| # | テスト対象 | 方法 |
|---|-----------|------|
| 1 | `get_new_candidates()` 正常系 | kabutan.get_new_high_stocks を mock → 未登録コードのみ抽出確認 |
| 2 | `get_new_candidates()` 空リスト | 空 DataFrame 返却確認 |
| 3 | univrse 追記ロジック | 一時 CSV で追加/更新/削除の動作確認 |
| 4 | 上限500削除 | 501行のテストCSV → 古い順に1行削除される確認 |
| 5 | fundamentals 初期化 | store.has_fundamentals() で書込確認 |
| 6 | cmd_daily データ不足 | 空 DataStore → warning 出力確認 |
| 7 | cmd_daily 正常系 | DataStore.get_ohlcv_batch / pipeline / generate_signals を mock → 表示確認 |

---

## 9. 変更ファイル一覧（実装時）

| # | ファイル | 操作 | 変更内容 |
|---|----------|------|----------|
| 1 | `config/universe.csv` | 編集 | added_at 列追加（既存行=today） |
| 2 | `data/kabutan.py` | 編集 | `get_new_candidates()` 追加 |
| 3 | `main.py` | 編集 | `_update_universe_from_kabutan()`, `_ensure_existing_fundamentals()`, `cmd_daily` 本実装, `--type all` 順序変更 |
| 4 | `data/store.py` | 編集 | `get_fundamentals_batch()`, `has_fundamentals()` 追加 |
| 5 | `config/settings.yaml` | 編集 | `data.max_universe_size: 500` 追加 |
| 6 | `docs/kabutan-redefine-plan.md` | 編集 | 本設計書 |

### テストファイル（新規）

| # | ファイル | 内容 |
|---|----------|------|
| 1 | `tests/test_main/test_kabutan_universe.py` | kabutan追記・上限削除・fundamentals初期化テスト |
| 2 | `tests/test_main/test_daily_pipeline.py` | cmd_daily のデータフローテスト |
