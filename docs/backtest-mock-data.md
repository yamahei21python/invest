# バックテスト検証用モックデータ設計

## 目的
実装がルール通り動いているか網羅検証するためのモックデータ。
**精度改善目的ではない**。バグ潰しと動作確認。

## 必要要件
- **260日分**（rolling_max(252)=NaN回避 + shift(1)で最初の値が出る）
- **4-5 symbol**（銘柄間分離・同時エントリー・資金制限検証）
- **多様パターン**（陽線/陰線、新高値、SL/TP、time_stop、earnings）

## データ構造

### 共通設定
```python
MOCK_START = datetime.date(2024, 1, 1)
N_DAYS = 260
```

### Symbol一覧

| Symbol | パターン | 価格帯 | 役割 |
|--------|----------|--------|------|
| **A** | 緩上昇 | 100→359 | 新高値シグナル多数、陽線多、TP半額発動 |
| **B** | 高値安定+出来高スパイク | 1000 | 出来高フィルタ・距離フィルタ検証 |
| **C** | ボックス | 500→550→500 | 信号ゼロ（is_new_high=False） |
| **D** | 急騰→急落 | 100→200→50 | SL確実発動、time_stop検証 |
| **E** | 上昇+決算日設定 | 200→400 | earnings bufferフィルタ検証 |

### 各行の詳細

#### Symbol A — 緩上昇 (100→359)
```
Close[t] = 100.0 + t        (t=0..259)
Open[t]  = Close[t] - 1.0   （ほぼ陽線）
High[t]  = Close[t] + 0.5
Low[t]   = Close[t] - 1.5
Volume   = 1,000,000 (constant)
```

- `is_new_high` が多数出現（100→359 上昇トレンド）
- `Close > Open` 陽線条件パス
- Shift(1)後 = T+1執行検証
- +20% TP発動確認

#### Symbol B — 高値安定 + 出来高スパイク
```
Close[t] = 1000.0 (constant)
Open[t]  = 1000.0
Volume:
  t=0..249:    1,000,000
  t=250..259:  3,000,000  ← 出来高3xスパイク
```
- `is_new_high = False`（値動きなし）。→ 信号ゼロで正しいことを確認
- ただし実際はrolling_maxよりCloseの方が高い...すなわち、Closeが1000固定でずっと同じならhigh_252も1000に近づくので`is_new_high=False`は正しい。
- 代わりに: 以下のパターンでis_new_highが発生するようにする

修正:
```
Close[t]:
  t=0..200: 1000.0 (constant)  
  t=201:    1100.0  ← 新高値（出来高スパイク同時）
  t=202:    1090.0  
  t=203:    1080.0
  ...
  t=259:    950.0   ← SL発動ライン
  
Volume:
  t=0..200: 1,000,000
  t=201:    3,000,000  ← volume_multiplier=2.0突破
```

#### Symbol C — ボックス (500→550→500)
```
Close[t]:
  t=0..129:  500.0 + sin(t * 0.05) * 50  (500±50で推移)
  t=130..259: 500.0 - sin(t * 0.01) * 30
  
High[t] = Close[t] + 2.0
Low[t]  = Close[t] - 2.0
Volume  = 1,000,000
```
- `is_new_high = False` を期待（値動きが範囲内）
- 信号ゼロの正しさを確認

#### Symbol D — 急騰→急落 (100→200→50)
```
Close[t]:
  t=0..100:  100.0 + t * 1.0  (100→200 上昇)
  t=101:     200.0            ← 新高値シグナル
  t=102..259: 200.0 - (t-101) * 2.0  (200→-118...min=50にclamp)

Open[t] = Close[t] - 1.0
Low[t]  = min(Close[t], Close[t] * 0.9)  ← 確実にSL発動
Volume  = 1,000,000
```
- `is_new_high=True` かつ entry 後 SL(-8%)確実発動 → ExitReason.STOP_LOSS確認
- time_stop_days=60 との関係も確認

#### Symbol E — 上昇 + 決算日設定
```
Close[t]: 200.0 + t * 0.5  (200→329)
Open[t] = Close[t] - 0.5
Volume = 1,000,000

追加列: next_earnings_date
  t=0..199: null  ← earningsフィルタ無効
  t=200..259: Date + 3  ← 決算3日後。earnings_buffer=7
```
- 決算日前後: `Date` が `next_earnings_date - 7` 以内なら信号 = False
- 決算日通過後の信号 = True を確認

### Fundamentals モック
```python
MOCK_FUNDA = pl.DataFrame({
    "symbol": ["A", "B", "C", "D", "E"],
    "sector": ["製造", "金融", "情報", "素材", "医薬"],
    "market_cap": [1_000_000_000_000] * 5,  # 1兆
    "next_earnings_date": [
        None,          # A: 無し
        None,          # B: 無し
        None,          # C: 無し
        None,          # D: 無し
        MOCK_START + datetime.timedelta(days=207),  # E: t=206 が決算7日前
    ],
    "fetched_at": [MOCK_START] * 5,
})
```

### 実際のテストヘルパーコード

```python
def build_mock_data() -> dict[str, pl.DataFrame]:
    """260日×5symbolのモックデータ生成"""
    N = 260
    start = datetime.date(2024, 1, 1)
    dates = [start + datetime.timedelta(days=i) for i in range(N)]

    # Symbol A: 緩上昇
    a_close = [100.0 + i for i in range(N)]
    # Symbol B: 高値安定→新高値→下落
    b_close = [1000.0] * 201 + [1100.0] + [1090.0 - (i-202)*10 for i in range(202, N)]
    b_close = [max(950.0, c) for c in b_close]
    b_vol = [1_000_000] * 201 + [3_000_000] + [1_000_000] * (N - 202)
    # Symbol C: ボックス
    c_close = [500.0 + math.sin(i * 0.05) * 50 for i in range(N)]
    # Symbol D: 急騰→急落
    d_close = [100.0 + i * 1.0 for i in range(101)]  # 0..100
    d_close += [200.0]  # t=101
    d_close += [max(50.0, 200.0 - (i-101) * 2.0) for i in range(102, N)]  # t=102..259
    # Symbol E: 緩上昇 + 決算日
    e_close = [200.0 + i * 0.5 for i in range(N)]

    symbols_data = {
        "A": (a_close, None, [open_minus1(a) for a in a_close]),
        "B": (b_close, b_vol, None),
        "C": (c_close, None, None),
        "D": (d_close, None, None),
        "E": (e_close, None, None),
    }

    def make_df(sym, close, vol=None, open_prices=None):
        return pl.DataFrame({
            "Date": dates,
            "symbol": [sym] * N,
            "Open": open_prices or [c - 1.0 for c in close],
            "High": [c + 0.5 for c in close],
            "Low": [max(0.1, c - (c * 0.9 if sym == "D" else 1.5)) for c in close],
            "Close": close,
            "Volume": vol or [1_000_000] * N,
        })

    return {sym: make_df(sym, close, vol, open_prices) for sym, (close, vol, open_prices) in symbols_data.items()}
```

## テストケース対応表

| # | 検証内容 | Symbol | 期待値 |
|---|----------|--------|--------|
| B1 | is_new_high判定 | A | 上昇トレンドで多数True |
| B2 | volume_multiplier=2.0 | B | t=201のみTrue（他日はFalse） |
| B3 | require_bullish | A | Close>Open日のみTrue |
| B4 | distance filter ≤5% | A | 急騰日(100→120等)は弾かれる |
| B7 | shift(1) T+1執行 | A | EntryDate=SignalDate+1営業日 |
| D1 | SL発動(-8%) | D | 急落後ExitPrice ≤ EntryPrice*0.92 |
| D2 | TP半額(+20%) | A | Entry後+20%到達でhalf_taken=True |
| D5 | time_stop(60日) | D | 60日経過→ExitReason.TIME_STOP |
| E1 | earnings buffer | E | 決算7日前はFalse、通過後True |
| F4 | データ不足(252日未満) | 新規F(10日) | high_252=null→信号False |
| A1 | 銘柄間分離 | Bの2000が他に漏れない | A/D/Eのhigh_252はBの値を含まない |
| C6 | size=0.2 | 全symbol | 並行ポジション=5(20%×5=100%) |

## DB検証・アナライザ検証

| # | 検証内容 | 方法 |
|---|----------|------|
| E1 | Total Return 手計算 | 全trade PnL合計 + 最終現金 = 最終equity |
| E2 | Max DD equity curve | peak→trough最大値を曲線から読む |
| E3 | Win Rate | 各trade PnLの符号別カウント |
| E5 | Profit Factor | (全利益trade PnL合計) / (全損失trade PnL合計) |
| E6 | vectorbt profit_factor fallback | mockでエラー→_safe_stats()呼出確認 |

## 実装方法

```python
# tests/conftest.py または tests/backtest/conftest.py に配置
@pytest.fixture(scope="session")
def mock_bt_data():
    """モックデータ（全テストで共通）"""
    ...

@pytest.fixture
def mock_funda():
    """モックfundamentals"""
    ...
```

## 注意点
- `rolling_max(252)` に `.over("symbol")` 必須（再発防止）
- 日経VI・HV20・market_filter 関係のテストはモックデータ範囲外（別途）
- 各symbolの挙動が想定通りか確認するためのミニ検証スクリプトも同梱
