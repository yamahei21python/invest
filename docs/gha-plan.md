# GHA 日次データ取得 — 計画

## 前提
- **リポジトリ**: Public
- **実行頻度**: 平日 16:30 JST（cron）+ 手動実行可
- **対象**: kabutanリスト更新 → universe.csv更新 → 全銘柄OHLCV取得（新規銘柄は2020年〜backfill）
- **データ保存**: GitHub Release (`data-latest` タグ) にParquet 4ファイルを格納

## アーキテクチャ

```
平日16:30 JST
    │
    ▼
┌─────────────────────────────────────────────┐
│  GHA: fetch-data workflow                    │
│                                             │
│  1. gh release download data-latest         │
│     → data/store/ に配置                    │
│  2. python main.py fetch-data               │
│     --type kabutan --kabutan-mode all       │
│     → kabutanリスト取得（cli/commands.py）  │
│     → universe.csv更新（data/universe.py）  │
│     → 全銘柄OHLCV差分取得（data/yahoo.py） │
│  3. universe.csv commit & push [skip ci]    │
│  4. gh release delete/create data-latest    │
│     → data/store/*.parquet upload           │
└──────────────┬──────────────────────────────┘
               │
    ┌──────────▼──────────┐
    │  GitHub Release     │
    │  tag: data-latest   │
    │  ~3.5MB (現行)      │
    └──────────┬──────────┘
               │
       ┌───────▼────────┐
       │  手元Mac        │
       │  python main.py │
       │  download-data  │
       │  → data/store/  │
       └────────────────┘
```

## Parquetファイル構成

```
data/store/                          # DataStore の store_dir
├── yahoo_ohlcv.parquet              # 銘柄OHLCV
├── yahoo_index.parquet              # 日経平均
├── vi_daily.parquet                 # 日経VI日次
├── vi_monthly.parquet               # 日経VI月次
└── kabutan_fundamentals.parquet     # fundamentals
```

Release upload対象: `data/store/*.parquet`

## 実装ファイル（3ファイル）

| # | ファイル | 内容 |
|---|---|---|
| 1 | `.github/workflows/fetch-data.yml` | GHAワークフロー新規 |
| 2 | `cli/commands.py` | `download-data` サブコマンド追加 |
| 3 | `tests/test_main/test_download.py` | download-data テスト |

## 1. `.github/workflows/fetch-data.yml`

```yaml
name: Fetch Daily Data

on:
  schedule:
    - cron: '30 7 * * 1-5'   # 平日 16:30 JST
  workflow_dispatch:
    inputs:
      kabutan-mode:
        description: 'high / low / all'
        required: false
        default: 'all'
        type: choice
        options: [high, low, all]

permissions:
  contents: write
  actions: write

jobs:
  fetch:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v4
      - run: uv sync

      # 前回データ復元（初回はスキップ）
      - name: Restore previous data
        continue-on-error: true
        run: |
          mkdir -p data/store
          gh release download data-latest \
            --pattern '*.parquet' --dir data/store --clobber \
            || echo "No previous release (first run)"
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}

      # データ取得（kabutan + universe更新 + OHLCV）
      - name: Fetch data
        run: |
          MODE=${{ github.event.inputs.kabutan-mode || 'all' }}
          uv run python main.py fetch-data --type kabutan --kabutan-mode "$MODE"

      # universe.csv commit
      - name: Commit universe changes
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add config/universe.csv
          git diff --cached --quiet || \
            git commit -m "chore: update universe.csv [skip ci]" && git push

      # Release更新
      - name: Upload data release
        run: |
          gh release delete data-latest --yes --cleanup-tag || true
          gh release create data-latest \
            data/store/yahoo_ohlcv.parquet \
            data/store/yahoo_index.parquet \
            data/store/vi_daily.parquet \
            data/store/vi_monthly.parquet \
            data/store/kabutan_fundamentals.parquet \
            --title "Data $(date +%Y-%m-%d)" \
            --notes "Automated daily data fetch"
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

## 2. `cli/commands.py` — `download-data` 追加

`main.py` の `cli()` に `download-data` サブコマンド追加 → `cmd_download_data` を `cli/commands.py` に実装。

```bash
python main.py download-data
```

処理内容:
1. `gh release view data-latest` で存在確認
2. `gh release download data-latest -p "*.parquet" -D data/store/ --clobber`
3. 各ファイルの行数・期間を表示

```python
def cmd_download_data(args: argparse.Namespace) -> None:
    """Download latest parquet data from GitHub Release."""
    import subprocess
    result = subprocess.run(
        ["gh", "release", "view", "data-latest", "--json", "tagName"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        print("No data release found. Run fetch-data workflow first.")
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
        print(f"  {f.name}: {len(df):,} rows{date_range}")
```

`main.py` 側の追加:
```python
# download-data サブコマンド
p_dl = sub.add_parser("download-data", help="最新データをReleaseからDL")

# cmd_map に追加
cmd_map["download-data"] = cmd_download_data,
```

## 3. テスト（`tests/test_main/test_download.py`）

| テスト | 内容 |
|---|---|
| `test_no_release` | `gh release view` 失敗 → エラーメッセージ |
| `test_download_success` | mock `subprocess.run` → Parquet作成 → 行数表示 |
| `test_mkdir_created` | `data/store/` 不在 → 自動作成 |

## リスク・対策

| リスク | 対策 |
|---|---|
| yfinance一時ban（GHA = Azure IP） | tenacity retry（既存5回/指数バックオフ） |
| 初回フル取得で30分超 | `timeout-minutes: 30`、失敗時は手動再実行 |
| Release蓄積 | `data-latest` を毎回上書き（delete → create） |
| `[skip ci]` で無限ループ防止 | commitメッセージに付与済 |
