# invest — 開発履歴

## Phase 6.5b（バックテスト基盤構築）
- **pipeline rolling_max バグ**: `rolling_max(252)` に `.over("symbol")` なし → 全銘柄跨いで計算。修正済。
- **vectorbt size default**: `size=None` → 全資金1ポジ → 僅か3トレード。`size=0.2 (percent)` で24トレードに改善。
- **vectorbt SL/TP**: `stop`/`tp`不是。`sl_stop`/`tp_stop` (小数) + `stop_entry_price=1` が正。
- **vectorbt profit_factor バグ**: read-only array → `_safe_stats()` fallback 追加。
- **BT結果**: 24 trades, +10.62%, PF=1.96, MaxDD=7.92%, WinRate=50%。

## Phase 6.5c（BT実行忠実性検証 — 47新規tests）

### 修正
- **vbt API変更**: `value_acc_gross` (旧) → `asset_value()` (新)。`callable()` チェックで両対応。
- **analyzer WR/PF**: vbt `stats()` のWR/PFはClosed tradesのみ → 全tradesから手計算に変更。
- **time_stop未実装**: vbt `exits` パラメータで time_stop(60d) exit signal を生成。

### 既知制約（doc化のみ）
- **SL/TP slippage**: 日足Close基準判定のためgap down時にSL-8%を超える損失発生（日足BTの宿命）。
- **未実装（実運用check_exitsのみ）**: trailing_stop, half-position TP, earnings check during holding。

## Phase 6.5d（ロバストネス・エッジケース — 29新規tests）

全エッジケースで既存コードの防御が正しく機能することを確認。コード修正は不要だった。

## Phase 6.6（kabutanスクレイピング修正 + データ基盤改善）

### kabutan.py
- **HTML構造変更対応**: 銘柄名が `<td>` → `<th scope="row">` に変更。`find_all(["td", "th"])` に修正。
- **列数変更**: `len(cells) < 13` → 11に調整（PER/PBR/利回り列は維持）。
- **ページネーション追加**: 52週高値/安値ページを全ページ巡回（空ページで停止）。
- **プライム市場限定**: URLに `?market=1&dispmode=normal&stc=code&stm=0` 追加。
- **ETF除外**: `ETF_NAME_RE` で名前ベース除外追加。`ETF_CODE_RE` は4桁英字suffixのみ対応。
- **52週安値対応**: `get_new_low_stocks()`, `get_stocks(mode)` 追加。

### universe.csv
- **source列追加**: `code,name,sector,source,added_at`。`source` = `"high"` / `"low"`。
  - `get_stocks("all")` はhighリスト優先で重複排除。各銘柄に元リスト由来のsource付与。
  - daily/backtest でsourceフィルタ → 対応戦略のみにsignal計算。

### yahoo.py（OHLCV取得）
- **backfill**: キャッシュにstart以前データない場合、不足分のみAPI取得。`BACKFILL_BUFFER_DAYS=7` で営業日ズレ考慮。
- **fetch_end <= start判定**: 既存データがstart+buffer内なら無駄API呼びなし。
- **yfinance警告抑制**: `warnings.filterwarnings` で `possibly delisted` 等を抑制。
- **get_ohlcv_batch**: start以前データない銘柄もbackfill対応。

### main.py（CLI）
- **`--kabutan-mode`**: `fetch-data` / `daily` / `backtest` に追加。`choices=["high", "low", "all"]`。
- **戦略自動決定**: `--strategy` 省略時、`--kabutan-mode` から自動決定（high→new_high, low→new_low, all→new_high）。
- **`--type kabutan`**: リスト更新 + 全universe銘柄のOHLCV取得を1コマンドで完結。
- **`_update_universe_from_kabutan`**: mode引数でhigh/low/all対応。source列をjoinで反映。
- **API/Cache表示**: `✓ cache (1543 rows)` / `✓ API (1543 rows)` で差分明示。
- **デフォルトstart**: `2024-01-01` → `2020-01-01` に変更。

### store.py
- **save_fundamentals 型不一致**: Null/Float64混合時の `pl.concat` エラー回避。cast_mapでupcast。
- **テスト**: 305→326 (+21テスト)。kabutan 9件、yahoo backfill 4件、CLI 8件。
