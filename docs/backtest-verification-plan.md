# 実データバックテスト検証計画 → ✅ 実装完了 (2026-04-30)

> **TDD実装**: 6テスト新規作成 → 赤 → `cmd_backtest` 修正 → 緑 (全230通過)
> 全テスト: 230 passed, 2 skipped, 4 errors (pre-existing scraping)

## 実装サマリ

### 変更内容
- `main.py` `cmd_backtest()`: `dummy_data = {}` → DataStore読込 + OHLCV + fundamentals join + per-symbol dict
- 新規テスト: `tests/test_main/test_cmd_backtest.py` (6 tests)

### テスト一覧
| テスト | 内容 | 期待 |
|--------|------|------|
| `test_missing_universe_file` | universe.csv無し | sys.exit(1) |
| `test_empty_universe_file` | universe.csv空 | sys.exit(1) |
| `test_empty_ohlcv_data` | OHLCV空 | early return (engine.run未呼) |
| `test_backtest_no_fundamentals` | fundamentals空 | ダミー値代替 + engine.run呼出 |
| `test_backtest_with_fundamentals` | OHLCV+fundamentals正常 | analyzer/check_kpi呼出確認 |
| `test_backtest_multiple_symbols` | 複数銘柄 | per-symbol dict 構築確認 |

### データフロー（新旧比較）

**Before**:
```
dummy_data: dict[str, Any] = {}
engine.run(dummy_data, ...)  # → 常に No trades
```

**After**:
```
DataStore → get_ohlcv_batch() → code列追加 → get_fundamentals_batch()
→ rename("symbol"→"code") → left_join(on="code") → per-symbol dict
→ engine.run(data, ...) → analyzer → report
```

### join実装のポイント
```python
# ✅ 推奨: rename して on="code" で結合（列衝突回避）
df_fund_renamed = df_fund.rename({"symbol": "code"})
df_joined = df_ohlcv.join(df_fund_renamed, on="code", how="left")
```

---

## 現状分析（2026-04-30）

### データ状態

| データ | 状態 | 詳細 |
|--------|------|------|
| yahoo_ohlcv.parquet | ✅ 取得済 | 28 symbols, 15,848 rows (2024-01-03 ~ 2026-04-27) |
| yahoo_index.parquet | ✅ 取得済 | ^N225 日経平均 |
| vi_daily.parquet | ✅ 取得済 | 日経VI日次 |
| vi_monthly.parquet | ✅ 取得済 | 日経VI月次 |
| kabutan_fundamentals.parquet | ✅ 生成済 | `_ensure_existing_fundamentals()` 経由 |
| universe.csv | ✅ 更新済 | added_at列追加済（29 symbols） |

### 解決した問題点

**`cmd_backtest` が実データ未接続** → ✅ DataStore 読込 + OHLCV/fundamentals join 実装済

---

`main.py` に以下を実装:

```python
def cmd_backtest(args: argparse.Namespace) -> None:
    # ... 既存: load_all, 設定読込, universe読込, strategy/pipeline/engine生成 ...
    # ... ここまでは全維持（L568〜L602） ...

    # ---- ここから L604 以降を書き換え ----
    # DataStore 初期化
    from data.store import DataStore
    store_dir = global_config["global"].get("store_dir", "./data/store")
    store = DataStore(store_dir)

    # fundamentals 初回初期化（ダミー値: market_cap=1兆, next_earnings_date=null）
    _ensure_existing_fundamentals(store, universe_path)

    # universe.symbols → yahoo受付可能な形式に変換（"7203" → "7203.T"）
    codes_raw = universe["code"].to_list()
    symbols = [f"{c}.T" for c in codes_raw]

    # 全銘柄OHLCV一括取得
    df_ohlcv = store.get_ohlcv_batch("yahoo", symbols, args.start, args.end)

    if df_ohlcv.is_empty():
        print("[backtest] ERROR: No OHLCV data. Run fetch-data first.")
        return

    # 実データから code 列追加（OHLCV symbol "7203.T" → code "7203"）
    df_ohlcv = df_ohlcv.with_columns(
        pl.col("symbol").str.replace(r"\.T$", "").alias("code")
    )

    # fundamentals join（symbol列衝突回避: renameしてon="code"で結合）
    codes_in_data = df_ohlcv["code"].unique().to_list()
    df_fund = store.get_fundamentals_batch(codes_in_data)

    if not df_fund.is_empty():
        # rename: fundamentals側の symbol("7203") → code に揃える
        df_fund_renamed = df_fund.rename({"symbol": "code"})
        df_joined = df_ohlcv.join(df_fund_renamed, on="code", how="left")
        print(f"[backtest] Fundamentals joined: {len(df_fund)} records")
    else:
        # fundamentals 未存在 → ダミー値で代替
        df_joined = df_ohlcv.with_columns([
            pl.lit(1_000_000_000_000.0).alias("market_cap"),
            pl.lit(None).cast(pl.Date).alias("next_earnings_date"),
            pl.lit("不明").alias("sector"),
        ])
        print("[backtest] WARNING: fundamentals未取得。ダミー値で代替")

    # per-symbol dict に分割
    data: dict[str, pl.DataFrame] = {}
    for sym in df_joined["symbol"].unique().to_list():
        sym_df = df_joined.filter(pl.col("symbol") == sym).sort("Date")
        data[sym] = sym_df
    print(f"[backtest] Data symbols: {len(data)}")

    # engine 実行
    result = engine.run(data, args.start, args.end)
    # ---- 以降 L609 以降は既存の analyzer/report 処理を維持 ----
```

#### 変更差分（最小）

| 行 | 削除 | 追加 |
|----|------|------|
| L604 | `dummy_data: dict[str, Any] = {}` | DataStore 初期化 + OHLCV取得 |
| L605 | `print(f"[backtest] Running...")` | `print(f"[backtest] Running...")`（維持） |
| L606 | `result = engine.run(dummy_data, args.start, args.end)` | → DataStore 読込 + join + engine.run() |
| L609 | `if result.portfolio is None:`（維持） | — |
| L613 | analyzer/report（維持） | — |

**注意点**:
- `load_all()` が L574 で呼ばれている → strategy 登録済
- `global_config` は L583 で `load_global_config()` により取得済（full dict）
- `universe_path` は L586-588 で取得済
- `universe` は L593 で `pl.read_csv` 済
- `strategy`, `pipeline`, `engine` は L600-602 で生成済

### Step 2: 実行コマンド

```bash
cd /Users/kohei/Myproject/invest

# 0. 初回: fundamentals 初期化確認
.venv/bin/python -c "
from data.store import DataStore
store = DataStore('data/store')
print('has fundas:', store.has_fundamentals())
"

# 1. バックテスト実行（実データ）
.venv/bin/python main.py backtest --strategy new_high --start 2024-01-01 --end 2025-06-01
```

### Step 3: 期待される出力パターン

**正常時（fundamentals あり）**:
```
[backtest] Strategy: new_high, Period: 2024-01-01 ~ 2025-06-01
[backtest] Universe: 29 stocks
[backtest] Running...
[backtest] Fundamentals joined: 29 records
[backtest] Data symbols: 28
[backtest] Total Return: XX.XX%
[backtest] Max DD: -XX.XX%
[backtest] Sharpe: X.XX
[backtest] Win Rate: XX.XX%
[backtest] Profit Factor: X.XX
[backtest] Trades: XX
[backtest] KPI: {...}
[backtest] Report saved: reports/backtest_new_high_2024-01-01_2025-06-01.html
```

**fundamentals 未存在時**:
```
[init] fundamentals.parquet initialized: 29 records
...
[backtest] Fundamentals joined: 29 records
```
または（既存ファンダ無視して空で始まった場合）:
```
[backtest] WARNING: fundamentals未取得。ダミー値で代替
```

**データ不足時**:
```
[backtest] ERROR: No OHLCV data. Run fetch-data first.
```

---

## 変更ファイル

| # | ファイル | 変更内容 |
|---|----------|----------|
| 1 | `main.py` | `cmd_backtest()` 内 L604〜L607 を DataStore読込 + join + per-symbol分割に差替え |
| 2 | このMD | 実装完了後、結果を追記 |

---

## 検証基準

| 指標 | 期待値 | 判断 |
|------|--------|------|
| トレード発生数 | 1以上 | シグナル生成→vectorbt連携正常 |
| Total Return | 数値出力（%表示） | vectorbt計算正常 |
| Max DD | -100%〜0% | ドローダウン計算正常 |
| Sharpe Ratio | 数値出力 | リスク調整後リターン計算正常 |
| Profit Factor | 数値出力 | PF計算正常 |
| Win Rate | 数値出力（%表示） | 勝率計算正常 |
| レポートHTML生成 | ファイル作成 | ReportGenerator連携正常 |

---

## 技術メモ

### `BacktestEngine.run()` の内部フロー（再確認）

```python
for symbol, df in data.items():
    featured = pipeline.add_features(df)
    # df: Date, symbol, Open, High, Low, Close, Volume, code,
    #     market_cap, next_earnings_date, sector（pass-through）
    # featured 追加列: high_252, vol_ma20, is_new_high

    sig = strategy.generate_signals(featured)
    # 使用列: is_new_high, high_252, Volume, vol_ma20, Close, Open,
    #         market_cap, next_earnings_date, Date
    # 戻値: [Date, symbol, signal]
```

### Polars join の列衝突

```python
# ⚠ 以下の方法は symbol 列が重複する
df_ohlcv.join(df_fund, left_on="code", right_on="symbol", how="left")
# → 自動で symbol_right が生成される場合あり

# ✅ 推奨: rename して from を揃える
df_fund_renamed = df_fund.rename({"symbol": "code"})
df_joined = df_ohlcv.join(df_fund_renamed, on="code", how="left")
# → 競合なし。結果: Date, symbol, Open, ..., code, sector, market_cap, next_earnings_date
```

### `_ensure_existing_fundamentals()` の動作

- `main.py:197-232` に定義済み
- 既存 `fundamentals.parquet` があればスキップ
- なければ universe.csv から `{symbol: code, sector, market_cap:1兆, next_earnings_date:null, fetched_at:today}` を生成
- `cmd_backtest` 内で、`store`, `universe_path` を渡して呼び出すだけでOK
