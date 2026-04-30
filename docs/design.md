# 詳細設計書 — invest アルゴリズム・トレードシステム

> 全フェーズのクラス設計・インターフェース定義。

## Phase 6.5: kabutan再定義 + daily本実装

> 詳細設計書: [`docs/kabutan-redefine-plan.md`](kabutan-redefine-plan.md)

### 変更概要

| 旧 | 新 |
|----|----|
| kabutan = シグナル生成の一次フィルター | kabutan = universe.csv 拡張ツール |
| daily と backtest でデータパス不一致 | daily/backtest 同一パス (Parquet→pipeline→signals) |
| universe.csv 静的 (added_atなし) | universe.csv 動的管理 (added_at, 上限500) |

### 追加メソッド

| ファイル | メソッド | 役割 |
|----------|----------|------|
| `data/kabutan.py` | `get_new_candidates(existing_codes)` | 未登録コード抽出 |
| `data/store.py` | `get_fundamentals_batch(symbols)` | 一括fundamentals取得 |
| `data/store.py` | `has_fundamentals()` | fundamentals存在確認 |
| `main.py` | `_resolve_universe_path(config)` | universe.csv パス解決 |
| `main.py` | `_update_universe_from_kabutan(store, config)` | kabutan追記 + 上限管理 |
| `main.py` | `_ensure_existing_fundamentals(store, path)` | 初回fundamentals初期化 |

### universe.csv スキーマ（変更）

```csv
code,name,sector,added_at
7203,トヨタ自動車,輸送用機器,2026-04-30
```

- `added_at`: 最後に新高値を確認した日（kabutan新高値リストに含まれると本日に更新）
- 上限500: 超過時は `added_at` 昇順（最も古い）から削除

### `--type all` 実行順

```
1. VI (日経VI)
2. index (日経平均)
3. kabutan → universe追記 + fundamentals保存 + 新規コードOHLCV自動取得
4. universe OHLCV (kabutan追記後のuniverse.csv再読込→全銘柄取得)
```

### Symbol join補正

OHLCV symbol ("7203.T") と fundamentals symbol ("7203") の不一致は `code` 列で解決:
```python
df_ohlcv.with_columns(
    pl.col("symbol").str.replace(r"\.T$", "").alias("code")
).join(df_fund, left_on="code", right_on="symbol", how="left")
```

---


```
Phase 0: config/ + pyproject.toml
    │
Phase 1: core/ (models → interfaces → registry)
    │
    ├─→ Phase 2: data/ (cache → kabutan, yahoo, vi, pipeline)
    │
    ├─→ Phase 3: strategies/new_high.py
    │
    ├─→ Phase 4: backtest/ (engine → analyzer → optimizer → report)
    │
    ├─→ Phase 5: portfolio/ + notifier/
    │
    └─→ Phase 6: main.py + tests/
            ├─→ tests/test_core/      ← Phase 1 依存
            ├─→ tests/test_strategies/ ← Phase 3 依存
            ├─→ tests/test_data/      ← Phase 2 依存
            ├─→ tests/test_backtest/  ← Phase 4 依存
            └─→ tests/test_portfolio/ ← Phase 5 依存
                    │
                    └─→ Phase 6.5: kabutan再定義 + daily本実装
                    └─→ Phase 7: strategies/new_low.py（将来）

    Phase 6 ────────────────────────────┐
    main.py + tests/                    │
            │                           │
            ├─→ Phase 6.5: kabutan再定義┘（universe追記, fundamentals管理, daily本実装）
            ├─→ Phase 7: new_low.py ←──┘（短期戦略追加）
```

---

## Phase 0: config/ + pyproject.toml

### `config/` ディレクトリ構成

```
config/
├── settings.yaml              # 全体設定（DB・データストア・バックテスト・通知）
├── strategies/
│   ├── new_high.yaml          # 新高値ブレイク戦略パラメータ
│   └── new_low.yaml           # 安値更新ショート戦略（Phase 7）
├── rules.md                   # 投資ルールブック（人間向け参照用）
└── universe.csv               # 銘柄ユニバース（added_at管理, 上限500, kabutan自動追記）
```

> YAML読込ルール: `main.py` は `config/strategies/{strategy_name}.yaml` を解決。
> `settings.yaml` はグローバル設定。戦略固有パラメータは各戦略YAMLに分離。

### `pyproject.toml`

```toml
[project]
name = "invest"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "polars>=1.0",
    "pyarrow",              # PolarsのParquet I/Oに必須
    "yfinance>=0.2",
    "requests>=2.31",
    "beautifulsoup4>=4.12",
    "tenacity>=8.2",
    "vectorbt>=0.26",
    "pandas>=2.0",
    "numpy>=1.26",
    "plotly>=5.18",
    "matplotlib>=3.8",
    "pyyaml>=6.0",
    "jinja2>=3.1",
    "exchange-calendars>=4.0",   # ★ 営業日カレンダー（TSE/XTKS内蔵）
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "pytest-mock>=3.12",
    "responses>=0.25",
    "mypy>=1.10",
    "ruff>=0.5",
]

[project.scripts]
invest = "main:cli"

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"

[tool.mypy]
strict = true

[tool.ruff]
line-length = 100
```

> **⚠️ vectorbt 互換性ブロッカー**:
> vectorbt 0.26.x は numba 0.56 系に依存し、numba 0.56 は numpy<1.24 を要求する。
> 一方、polars>=1.0 は numpy>=1.26.4 を要求するため、**Python 3.9 環境では依存競合が解決できない**。
> 解決策: **Python 3.12 + uv 仮想環境**で管理（`requires-python = ">=3.12"`）。
> Python 3.12 では vectorbt の最新版が numpy 1.26+ と互換あり。
> `uv sync` で依存解決を一元管理すること。

### `config/settings.yaml`

```yaml
global:
  db_path: "./portfolio/invest.db"
  store_dir: "./data/store"       # ★ 中央Parquetストア（銘柄別ファイルではなく1ファイル統合）
  default_strategy: "new_high"

data:
  primary: "kabutan"
  secondary: "yfinance"
  request_interval: 1.5        # スクレイピング間隔（秒）
  store_format: "parquet"      # DataStore の保存形式
  default_period_days: 504     # 2年分
  retry:
    stop_after_attempt: 5
    wait_exponential_min: 2
    wait_exponential_max: 30

backtest:
  initial_capital: 1000000
  commission_pct: 0.001        # 片道 0.1%（vectorbtのfeesに渡す値）
  slippage_pct: 0.0005         # スリッページ 0.05%
  universe: "./config/universe.csv"  # バックテスト用銘柄ユニバース（静的定義）

notifier:
  discord:
    enabled: false
    webhook_url: ""
  console:
    enabled: true
```

### `config/strategies/new_high.yaml`

```yaml
screener:
  high_period_days: 252
  market_cap_min: 1000000000    # 100億円
  volume_avg_period: 20
  volume_multiplier: 1.5

entry:
  price_change_min_pct: 3.0
  volume_multiplier: 2.0
  require_bullish: true
  max_upper_shadow_ratio: 0.5   # 上ヒゲ ≤ 実体の50%
  max_distance_from_breakout_pct: 5.0
  execution: "next_open"
  earnings_buffer_days: 7      # 決算発表N日前のエントリーを除外

exit:
  stop_loss_pct: 8.0
  take_profit_pct: 20.0
  take_profit_action: "half"    # "half" or "full"
  # trailing_stop_range は take_profit到達後に有効化。
  # trailing_stop_range[0]を初期値、highest更新に応じて[0]→[1]へスライド。
  trailing_stop_range: [5.0, 10.0]  # min〜max（利益成長に応じて広げる）。_get_trailing_pct() が参照
  time_stop_days: 60          # 暦日（60暦日 ≒ 42営業日）。★ deprecated: time_stop_bdays 導入後に削除
  time_stop_bdays: 42         # ★ 営業日カレンダー導入後はこちらを優先
  time_stop_min_gain_pct: 10.0
  stop_limit_decline_pct: 7.0   # ★ ストップ安判定閾値（前日終値からの下落率%）。東証プライム:8%/スタンダード:10%/グロース:13%程度

risk:
  max_position_pct: 20.0
  min_position_pct: 10.0
  max_positions: 5
  max_sector_pct: 30.0
  max_portfolio_risk_pct: 2.0

market_filter:
  index: "^N225"
  trend_ma_period: 200
  max_decline_from_high_pct: 10.0
  volatility_source: "vi"       # "vi" (日経VI) or "hv" (ヒストリカルボラティリティ)
  max_vix: 25.0                 # VI値の閾値（volatility_source="vi"時）
  hv_period: 20                 # HV計算期間（volatility_source="hv"時）
  hv_threshold: 25.0            # HV年率%の閾値（volatility_source="hv"時）
```

### `config/universe.csv`

```csv
code,name,sector
7203,トヨタ自動車,輸送用機器
9984,ソフトバンクグループ,情報・通信業
6890,フェローテク・ホールディングス,電気機器
7735,SCREENホールディングス,電気機器
...
```

> バックテストの再現性を確保するため、銘柄ユニバースは静的CSVで管理。
> 実運用時はkabutanの新高値リストを動的に使用。

---

## Phase 1: core/

### `core/models.py`

```python
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
import datetime

class Direction(Enum):
    LONG = "LONG"
    SHORT = "SHORT"

class SignalType(Enum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    # ※ 現在は未使用。将来のシグナル分類・UI表示用に予約。

class ExitReason(Enum):
    STOP_LOSS = "SL"
    TAKE_PROFIT = "TP"
    TRAILING_STOP = "TS"
    TIME_STOP = "TIME"
    EARNINGS = "ER"              # ★ 決算跨ぎ決済

class MarketCondition(Enum):
    GREEN = "GREEN"   # エントリー許可
    RED = "RED"       # エントリー停止

@dataclass(frozen=True)
class Signal:
    """エントリーシグナル（不変）"""
    symbol: str
    date: datetime.date
    direction: Direction
    price: float
    stop_loss: float

@dataclass(frozen=True)
class ExitSignal:
    """エグジットシグナル（不変）"""
    symbol: str
    date: datetime.date
    reason: ExitReason
    price: float
    quantity: int     # 部分決済（半分利確）をサポート

@dataclass
class Position:
    """保有ポジション（可変）"""
    symbol: str
    entry_date: datetime.date
    entry_price: float
    quantity: int
    direction: Direction
    stop_loss: float
    highest_price: float       # ★ entry_price で初期化（LONG用: トレーリング基準）
    lowest_price: float        # ★ entry_price で初期化（SHORT用: トレーリング基準）
    sector: str
    strategy_name: str
    half_taken: bool = False   # TP後の二重利確防止フラグ
    stop_loss_hit: bool = False  # ★ SL到達したが約定不能（ストップ安）フラグ
    next_earnings_date: datetime.date | None = None  # ★ 次回決算発表日
```

### `core/interfaces.py`

```python
from abc import ABC, abstractmethod
import polars as pl
from core.models import Signal, ExitSignal, Position, MarketCondition

class DataSource(ABC):
    """データ取得の抽象基底クラス"""

    @abstractmethod
    def get_ohlcv(self, symbol: str, start: str, end: str) -> pl.DataFrame:
        """銘柄のOHLCVデータをPolars DataFrameで返す"""

    @abstractmethod
    def get_stock_list(self) -> pl.DataFrame:
        """全銘柄リストを返す（symbol, name, sector, market_cap列）"""


class Strategy(ABC):
    """戦略プラグインの抽象基底クラス"""

    name: str
    config: dict

    @abstractmethod
        def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
        """エントリーシグナル生成（ベクター演算のみ）

        Args:
            df: OHLCV + 指標列を含むPolars DataFrame。
                 単一銘柄の全期間データを想定。
                 必須カラム: Date, Open, High, Low, Close, Volume,
                             high_252, vol_ma20, is_new_high, next_earnings_date,
                             sector, symbol, market_cap

        Returns:
            pl.DataFrame: 入力と同じ行数のDataFrame。
            "Date"列（Date）, "symbol"列（String）, "signal"列（Boolean）を持つ。
            バックテスト時に _pivot_signals で wide フォーマットに変換。
        """

    @abstractmethod
    def check_exits(
        self,
        positions: list[Position],
        market_data: dict[str, pl.DataFrame],
    ) -> list[ExitSignal]:
        """実運用時のエグジット判定。バックテスト時は呼ばれない。"""

    @abstractmethod
    def should_trade(self, market_data: pl.DataFrame) -> MarketCondition:
        """市場環境判定。GREEN/REDの解釈は戦略側にカプセル化。

        Args:
            market_data: 市場データDataFrame。必須カラム:
              - Close (Float64): 日経平均終値
              - VI_Close (Float64): 日経VI終値（volatility_source="vi"時）
              - HV20 (Float64): 20日ヒストリカルボラティリティ（年率%）（volatility_source="hv"時）
        """

    @abstractmethod
    def calculate_size(
        self,
        capital: float,
        entry_price: float,
        stop_loss: float,
    ) -> int:
        """ポジションサイズ計算（株数）。"""


class Notifier(ABC):
    """通知の抽象基底クラス"""

    @abstractmethod
    def send(self, title: str, message: str) -> None:
        """通知送信"""
```

### `core/registry.py`

```python
from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from core.interfaces import Strategy

_strategies: dict[str, type[Strategy]] = {}

def register(name: str):
    """デコレータ: 戦略クラスをレジストリに登録"""
    def wrapper(cls: type[Strategy]) -> type[Strategy]:
        _strategies[name] = cls
        return cls
    return wrapper

def get_strategy(name: str, config: dict) -> Strategy:
    """名前から戦略インスタンスを生成"""
    if name not in _strategies:
        available = ", ".join(list_strategies()) or "(none)"
        raise ValueError(f"Unknown strategy: {name}. Available: {available}")
    return _strategies[name](config)

def list_strategies() -> list[str]:
    """登録済み戦略名一覧"""
    return sorted(_strategies.keys())
```

---

## Phase 2: data/

### `data/store.py`

```python
class DataStore:
    """中央Parquetストア — 全銘柄データを1ファイルに統合管理

    ファイル構成:
        data/store/
        ├── yahoo_ohlcv.parquet           # Date, symbol, Open, High, Low, Close, Volume
        ├── yahoo_index.parquet           # Date, symbol(指数コード), Open, High, Low, Close, Volume
        ├── vi_daily.parquet              # Date, Close, Open, High, Low（日経VI日次）
        ├── kabutan_fundamentals.parquet  # symbol, sector, market_cap, next_earnings_date, fetched_at（main.py管理）
        └── ...

    設計方針:
        - 全銘柄を1ファイルに格納（銘柄別ファイルは廃止）
        - BT実行時は1回の pl.scan_parquet() で全銘柄読込 → 爆速
        - 不足データのみ API 呼出 → Parquet に追記 → 完全な再現性
        - 重複排除: Date + symbol の複合キーで upsert
    """

    def __init__(self, store_dir: str = "data/store") -> None:
        """ストアディレクトリを初期化。
        存在しない場合は自動作成: Path(store_dir).mkdir(parents=True, exist_ok=True)
        """

    def get_ohlcv(
        self, source: str, symbol: str, start: str, end: str,
    ) -> pl.DataFrame | None:
        """指定銘柄・期間のデータを取得

        Args:
            source: "yahoo" | "yahoo_index"
            symbol: 銘柄コード（例: "7203.T", "^N225"）
            start, end: 日付範囲（YYYY-MM-DD）

        Returns:
            指定期間が完全にカバーされていれば DataFrame、不足時は None
        """

    def get_ohlcv_batch(
        self, source: str, symbols: list[str], start: str, end: str,
    ) -> pl.DataFrame:
        """★ BT用: 複数銘柄一括取得

        1回の Parquet 読込で全銘柄のデータを返す。
        不足銘柄/期間がある場合は空の DataFrame を返す（呼出側で API fetch 判定に使用）。

        Returns:
            pl.DataFrame: Date, symbol, Open, High, Low, Close, Volume
            ※ 指定期間・指定銘柄でフィルタ済み
        """

    def has_data(
        self, source: str, symbol: str, start: str, end: str,
    ) -> bool:
        """指定期間のデータが揃っているか判定"""

    def missing_symbols(
        self, source: str, symbols: list[str], start: str, end: str,
    ) -> list[str]:
        """★ BT用: 不足銘柄リストを返す（API呼出前に使用）"""

    def save(self, source: str, df: pl.DataFrame) -> None:
        """DataFrameをParquetに保存

        既存データとの重複排除（Date + symbol ユニーク）:
          1. 既存Parquetを読込（存在すれば）
          2. 新規df と join して upsert
          3. Date順でソートして書戻し
        """

    def get_fundamentals(self, symbol: str) -> dict | None:
        """kabutan_fundamentals.parquet からセクター等を取得"""

    def get_fundamentals_batch(self, symbols: list[str]) -> pl.DataFrame:
        """複数銘柄のfundamentalsを一括取得（left_join用）"""

    def has_fundamentals(self) -> bool:
        """fundamentals.parquet が存在し、空でないか判定"""

    def save_fundamentals(self, df: pl.DataFrame) -> None:
        """fundamentals DataFrame を一括保存（upsert）"""

    def _parquet_path(self, source: str) -> Path:
        """source → ファイルパス解決
        "yahoo" → store_dir/yahoo_ohlcv.parquet
        "yahoo_index" → store_dir/yahoo_index.parquet
        "vi" → store_dir/vi_daily.parquet
        "fundamentals" → store_dir/kabutan_fundamentals.parquet
        """
```

### `data/kabutan.py`

> **スクレイピング調査結果（2026-04-30検証済）**
>
> kabutanのURL構造を実際に検証し、以下を確認済み:
>
> | 機能 | URL | 備考 |
> |---|---|---|
> | 52週高値更新 | `/warning/record_w52_high_price` | ページネーションなし（全件1ページ） |
> | 年初来高値更新 | `/warning/?mode=3_3` | ページネーションあり（page=1..N） |
> | 52週安値更新 | `/warning/record_w52_low_price` | ページネーションなし |
> | 年初来安値更新 | `/warning/?mode=3_4` | ページネーションあり |
> | 株価上昇率 | `/warning/?mode=2_1` | ページネーションあり |
> | 出来高ランク | `/warning/volume_ranking` | ページネーションあり |
> | OHLCV（日足） | `/stock/kabuka?code={symbol}` | 約30行（約1ヶ月分）を表示 |
> | 基本情報 | `/stock/?code={symbol}` | 業種/市場/時価総額/決算発表日 |
> | 業績テーブル | `/stock/finance?code={symbol}` | 決算期/売上高/営業益等 |
> | 銘柄探検 | `/tansaku/?mode=2_0311` | 出来高急増等のスクリーニング |
>
> **注意**: `/stock/newhigh` は **404**（削除済み）。新高値リストは `/warning/record_w52_high_price` を使用。
>
> **ランキングテーブル共通構造**（table[2], 13行/ページ）:
> ```
> セル: [0]コード [1]銘柄名 [2]市場 [3]概要icon [4]chart icon
>       [5]株価 [6]空 [7]前日比 [8]前日比% [9]news icon
>       [10]PER [11]PBR [12]利回り
> ```
>
> **ページネーション query params**（`?mode=3_3`系）:
> - `page={1,2,...,N}` — ページ番号
> - `market={1=プライム, 2=スタンダード, 3=グロース}` — 市場フィルタ
> - `capitalization={0=全, 1=-50億, 2=50-100億, 3=100-300億, 4=300-1000億, 5=1000億-}` — 時価総額フィルタ
>
> **基本情報抽出元**: `/stock/?code={symbol}` → `div.stockinfo_pts_h` のテキスト
> - 業種: 正規表現 `r"業績\s*([^\d]+?)(?:単位|\d)"` で抽出
> - 決算発表日: `r"決算発表予定日\s*(\d{4}/\d{1,2}/\d{1,2})"`
> - 時価総額: `r"時価総額\s*([0-9,.]+兆?[0-9,.]*億?円)"`
> - PER/PBR: `r"PER\s*([\d.]+)倍"` / `r"PBR\s*([\d.]+)倍"`
>
> **ETF除外**: コード末尾が英字（`133A`, `138A`等）または1xxx台の証券コードはETF/ETN。
> 個別株スクリーニング時は除外必須。

```python
from tenacity import retry, stop_after_attempt, wait_exponential

class KabutanScraper(DataSource):
    """株探スクレイピング（新高値銘柄一覧 + OHLCV + 業績）

    スクレイピング間隔: 1.5秒（tenacityで429/500系をリトライ）
    """

    BASE_URL = "https://kabutan.jp"

    # ★ ランキングページURL定数
    W52_HIGH_URL = "/warning/record_w52_high_price"   # 52週高値更新（ページネーションなし）
    W52_LOW_URL = "/warning/record_w52_low_price"     # 52週安値更新（ページネーションなし）
    YTD_HIGH_URL = "/warning/?mode=3_3"               # 年初来高値更新（ページネーションあり）
    YTD_LOW_URL = "/warning/?mode=3_4"                 # 年初来安値更新（ページネーションあり）
    KABUKA_URL = "/stock/kabuka?code={symbol}"         # OHLCV日足（約30行/1ヶ月分、ページネーションあり）
    KABUKA_WEEKLY_URL = "/stock/kabuka?code={symbol}&ashi=wek"  # 週足（約30行、ページネーションあり）
    STOCK_URL = "/stock/?code={symbol}"                # 基本情報（業種/時価総額/決算日）
    FINANCE_URL = "/stock/finance?code={symbol}"        # 業績テーブル

    # ★ ETF除外パターン（コード末尾英字 = ETF/ETN）
    ETF_CODE_RE = re.compile(r"^\d{4}[A-Z]$")

    def __init__(self, store: DataStore, config: dict) -> None:
        self.store = store
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ..."
        })
        self.interval = config.get("request_interval", 1.5)
        retry_cfg = config.get("retry", {})
        self.max_retries = retry_cfg.get("stop_after_attempt", 5)

    # --- DataSource ABC 実装 ---

    def get_ohlcv(self, symbol: str, start: str, end: str) -> pl.DataFrame:
        """個別銘柄OHLCV取得 — NotImplementedError
        kabutan OHLCVは不使用。YahooFetcher を使用すること。
        """

    def get_stock_list(self) -> pl.DataFrame:
        """新高値更新銘柄一覧（get_new_high_stocks に委譲）"""

    def get_new_candidates(self, existing_codes: set[str]) -> pl.DataFrame:
        """新高値リストから未登録銘柄を抽出（fundamentals込）。
        get_new_high_stocks() → existing_codes フィルタ → 各候補のfundamentals取得
        戻り値: code, name, sector, market_cap, next_earnings_date の DataFrame
        ※ Phase 6.5: universe.csv 自動追記用。new_high → universe 拡張ツールとして活用
        """

    # --- kabutan 独自メソッド ---

    def get_new_high_stocks(self, date: str | None = None) -> pl.DataFrame:
        """52週高値更新銘柄一覧
        URL: /warning/record_w52_high_price （ページネーションなし、全件1ページ）

        引数:
            date: 未使用（当該ページは当日分のみ表示のため）
                  将来の日付指定が必要な場合は /warning/?mode=3_3&page=1..N を使用

        返り値列: code, name, market, price, change, change_pct, PER, PBR, yield_pct

        実装詳細:
            1. table[2] を取得（table[0]=マーケット概況, table[1]=広告）
            2. ヘッダー行をスキップ、code列が r"^\\d{4}[A-Z]?$" に一致する行のみ抽出
            3. セル[3]=概要icon, [4]=chart icon, [6]=空, [9]=news icon → スキップ
            4. ETF/ETN（コード末尾英字）を除外して返却
        """

    def get_year_high_stocks(self, page: int = 1) -> tuple[pl.DataFrame, bool]:
        """年初来高値更新銘柄一覧（ページネーション対応）
        URL: /warning/?mode=3_3&page={page}

        Returns:
            tuple: (DataFrame, has_next_page)
            DataFrame列: code, name, market, price, change, change_pct, PER, PBR, yield_pct
        """

    def get_fundamentals(self, symbol: str) -> dict:
        """業績データ（売上・営業利益・EPS・時価総額・セクター・次回決算発表日）

        データ取得元:
            - 基本情報: /stock/?code={symbol} → div.stockinfo_pts_h
              - 業種: re.search(r"業績\\s*([^\\d]+?)(?:単位|\\d)", text)
              - 決算発表日: re.search(r"決算発表予定日\\s*(\\d{4}/\\d{1,2}/\\d{1,2})", text)
              - 時価総額: re.search(r"時価総額\\s*([0-9,.]+兆?[0-9,.]*億?円)", text)
            - 業績テーブル: /stock/finance?code={symbol} → div.fin_year_t0_d > table

        Returns:
            dict: {
                "sector": str,
                "market": str,          # "東証Ｐ", "東証Ｓ", etc.
                "market_cap": float,    # 単位: 億円
                "next_earnings_date": datetime.date | None,
                "PER": float | None,
                "PBR": float | None,
                ...
            }
        """

    def get_next_earnings_date(self, symbol: str) -> datetime.date | None:
        """次回決算発表日を返す（不明ならNone）"""

    def get_new_candidates(self, existing_codes: set[str]) -> pl.DataFrame:
        """新高値リストから未登録銘柄を抽出（fundamentals込）。
        get_new_high_stocks() → existing_codes フィルタ → 各候補のfundamentals取得
        戻り値: code, name, sector, market_cap, next_earnings_date の DataFrame
        空の場合は空 DataFrame を返す。
        """

    # --- 内部メソッド（パース） ---

    def _parse_ranking_table(self, html: str) -> pl.DataFrame:
        """ランキングページのテーブル[table[2]]をPolars DataFrameにパース
        共通構造: [0]コード [1]銘柄名 [2]市場 [5]株価 [7]前日比
                  [8]前日比% [10]PER [11]PBR [12]利回り
        """

    # --- 内部メソッド ---

    @retry(
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry_error_callback=lambda _: None,  # 全失敗時はNone
    )
    def _fetch_with_retry(self, url: str) -> requests.Response:
        """tenacityで429/500系をリトライ"""

    def _parse_ohlcv_html(self, html: str) -> pl.DataFrame:
        """/stock/kabuka のHTMLテーブルをPolars DataFrameにパース
        ヘッダー「日付」+「始値」を含むテーブルを自動検索。
        Volume列は cells[7]「売買高(株)」から取得。
        """
```

### `data/yahoo.py`

```python
class YahooFetcher(DataSource):
    """yfinance連携（バックテスト用過去データ・指数データ）"""

    def __init__(self, store: DataStore, config: dict) -> None: ...

    def get_ohlcv(self, symbol: str, start: str, end: str) -> pl.DataFrame:
        """yfinance経由でOHLCV取得 → Polars変換
        1. store.get_ohlcv("yahoo", symbol, start, end) を確認
        2. 不足 → yfinance API → Adj Close 処理 → store.save()
        3. 再度 store から取得して返却
        """

    def get_ohlcv_batch(self, symbols: list[str], start: str, end: str) -> pl.DataFrame:
        """★ BT用: 複数銘柄一括取得
        1. store.get_ohlcv_batch("yahoo", symbols, start, end)
        2. 不足銘柄のみ yfinance API → store.save() → 再取得
        ※ 全銘柄が store にあれば API 呼出ゼロで完了（高速・再現性）
        """

    def get_stock_list(self) -> pl.DataFrame:
        """東証上場銘柄一覧
        ※ 注意: yfinanceの銘柄リストは不完全。欠損あり。
        実運用のスクリーニングはkabutanを優先。
        バックテストは config/universe.csv を使用。
        """

    def get_index(self, symbol: str = "^N225", period: str = "2y") -> pl.DataFrame:
        """指数データ取得（市場環境フィルタ用）"""
```

### `data/vi.py`

```python
class NikkeiVIFetcher:
    """日経VI（日経225ボラティリティ指数）取得 — 日経公式CSV

    データソース: https://indexes.nikkei.co.jp/nkave/historical/
    - 日次CSV: 2023/01/04〜現在（約3年）
    - 月次CSV: 2016/01〜現在（約10年）
    - エンコーディング: Shift-JIS
    - 最終行に著作権文言あり（除去必須）
    """

    DAILY_URL = (
        "https://indexes.nikkei.co.jp/nkave/historical/"
        "nikkei_stock_average_vi_daily_jp.csv"
    )
    MONTHLY_URL = (
        "https://indexes.nikkei.co.jp/nkave/historical/"
        "nikkei_stock_average_vi_monthly_jp.csv"
    )

    def __init__(self, store: DataStore) -> None:
        self.store = store

    def get_daily_vi(self) -> pl.DataFrame:
        """日次VI取得 → Polars DataFrame
        Returns:
            pl.DataFrame: カラム = Date, Close, Open, High, Low
        """

    def get_monthly_vi(self) -> pl.DataFrame:
        """月次VI取得（長期分析用）
        Returns:
            pl.DataFrame: カラム = Date, Close
        """

    def get_vi_for_period(self, start: str, end: str) -> pl.DataFrame:
        """指定期間のVI抽出
        - start >= "2023-01-04": 日次CSVから取得
        - start < "2023-01-04": 月次CSVから取得し、日次データと結合
        """
```

### `data/pipeline.py`

```python
class DataPipeline:
    """データ加工パイプライン — 指標計算を一元管理

    各DataSourceが取得した生OHLCVデータに対して、
    high_252 / vol_ma20 / HV20 等の指標を付加する。
    ルックアヘッドバイアス防止（shift(1)）もここで担保。
    """

    def __init__(self, vi_fetcher: NikkeiVIFetcher | None = None) -> None:
        self.vi_fetcher = vi_fetcher

    def add_features(self, df: pl.DataFrame) -> pl.DataFrame:
        """個別銘柄データに指標列を追加

        追加カラム:
          - high_252: Close.rolling_max(252).shift(1) — 当日を含めない
          - vol_ma20: Volume.rolling_mean(20).shift(1) — 当日を含めない
          - is_new_high: Close > high_252（null時はFalse）
        """
        return df.with_columns([
            pl.col("Close").rolling_max(252).shift(1).alias("high_252"),
            pl.col("Volume").rolling_mean(20).shift(1).alias("vol_ma20"),
            (pl.col("Close") > pl.col("Close").rolling_max(252).shift(1))
                .fill_null(False).alias("is_new_high"),
        ])

    def get_market_data(
        self, n225_df: pl.DataFrame, start: str, end: str,
    ) -> pl.DataFrame:
        """市場環境判定用データを構築

        日経平均 + 日経VI（またはHV）を結合したDataFrameを返す。
        should_trade() に直接渡せる。

        Args:
            n225_df: yfinance等で取得した日経平均OHLCVデータ
            start, end: 指定期間

        Returns:
            pl.DataFrame: カラム = Date, Close, VI_Close, HV20
              - VI_Close: 日経VI終値（2023〜）、以前はnull
              - HV20: 日経平均の20日HV（年率%）— 常に計算可能

        実装詳細:
            1. n225_df から HV20 計算:
               daily_returns = Close.pct_change()
               HV20 = daily_returns.rolling_std(20) * sqrt(252) * 100  # 年率%
               ※ rolling_std(20) の最初19行はnullになる。min_periods=20（デフォルト）。
                  should_trade で HV20 が null の期間は GREEN 扱いにする（データ不足で市場を閉じない）。
            2. 日経VIデータ取得:
               - start >= "2023-01-04": get_daily_vi() から日次取得
               - start < "2023-01-04": get_monthly_vi() で補完（月次→前方補完）
            3. 日付で asof_join（n225_df 基準）:
               - n225_df の各日付に対して直近のVI値を結合
               - VI が null の期間はそのまま null（should_trade側でHV fallback）
            4. 期間フィルタ: start <= Date <= end
        """
```

---

## Phase 2.5: data/calendar.py — 営業日カレンダー

### `data/calendar.py`

```python
import exchange_calendars as xcals
import datetime

class TradingCalendar:
    """東京証券取引所の営業日カレンダー

    exchange_calendars ライブラリで TSE (XTKS) カレンダーを提供。
    シングルトンパターンでインスタンスを共有。

    導入タイミング: Phase 2 の data/ 実装完了後。
    """

    _instance: "TradingCalendar | None" = None

    def __new__(cls) -> "TradingCalendar":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._calendar = xcals.get_calendar("XTKS")
        return cls._instance

    def sessions_between(
        self, start: datetime.date, end: datetime.date,
    ) -> int:
        """2つの日付間の営業日数（start, end は含まない）
        check_exits の time_stop 判定で使用:
          sessions_between(entry_date, today) >= time_stop_bdays

        Args:
            start: 開始日（エントリー日等）
            end: 終了日（当日等）
        """
        sessions = self._calendar.sessions_in_range(start, end)
        return max(0, len(sessions) - 1)  # start, end を除外

    def is_session(self, date: datetime.date) -> bool:
        """指摘日が営業日か判定"""
        return self._calendar.is_session(date)

    def next_session(self, date: datetime.date) -> datetime.date:
        """次の営業日を返す"""
        return self._calendar.next_session(date).date()

    def prev_session(self, date: datetime.date) -> datetime.date:
        """前の営業日を返す"""
        return self._calendar.previous_session(date).date()

    def sessions_in_range(
        self, start: datetime.date, end: datetime.date,
    ) -> list[datetime.date]:
        """指定期間の営業日一覧"""
        return [s.date() for s in self._calendar.sessions_in_range(start, end)]
```

### 営業日カレンダー導入計画

```
Phase 2.5: data/calendar.py を追加
    │
    ├─→ check_exits: (today - entry_date).days >= 60
    │           → TradingCalendar.sessions_between(entry_date, today) >= 42
    │
    ├─→ YAML: time_stop_days: 60 (deprecated)
    │           → time_stop_bdays: 42 を新設（両方ある場合は bdays 優先）
    │
    └─→ ※ 切替不要（すでに営業日ベース）:
            - high_period_days: 252  → DataFrame 行数 = 営業日
            - trend_ma_period: 200   → 同上
            - volume_avg_period: 20  → 同上
            - hv_period: 20          → 同上
            - earnings_buffer_days: 7 → 決算日自体が暦日。暦日維持
```

> **導入Phase**: Phase 2 の data/ 実装完了直後。Phase 3（strategies/）開始前に導入。
> Phase 3 の `check_exits` が `TradingCalendar` を使用するため。

---

## Phase 3: strategies/new_high.py

```python
import polars as pl
from core.registry import register
from core.interfaces import Strategy
from core.models import (
    Signal, ExitSignal, Position, MarketCondition, Direction, ExitReason,
)

@register("new_high")
class NewHighStrategy(Strategy):
    name = "new_high"

    def __init__(self, config: dict) -> None:
        self.config = config
        self.screener_cfg = config["screener"]
        self.entry_cfg = config["entry"]
        self.exit_cfg = config["exit"]
        self.risk_cfg = config["risk"]
        self.market_cfg = config["market_filter"]

    def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
        """Polars Expr APIでベクター演算。中間変数なしで一括計算。

        dfの必須列: Date, Open, High, Low, Close, Volume,
                   high_252, vol_ma20, is_new_high, next_earnings_date, sector, symbol,
                   market_cap（実運用時: kabutan取得、BT時: null→スキップ）
        ※ high_252, vol_ma20, is_new_high は DataPipeline.add_features() で計算済み。
           strategy側で再計算せず、pipeline結果を直接参照する（二重計算防止）。
        ※ next_earnings_date は KabutanScraper.get_next_earnings_date() で取得済み。

        Returns:
            pl.DataFrame: "Date", "symbol", "signal" 列を持つDataFrame。
            symbol列はマルチ銘柄時の紐付けに使用。
        """
        cfg = self.entry_cfg
        scfg = self.screener_cfg
        signals = df.select(
            pl.col("Date"),
            pl.col("symbol") if "symbol" in df.columns else pl.lit("unknown").alias("symbol"),
            # ★ is_new_high は pipeline で計算済み。再計算なし。
            (
                pl.col("is_new_high")                     # pipeline計算済み: Close > high_252.shift(1)
                & (pl.col("Close") > pl.col("Open"))      # 陽線
                & (pl.col("Volume") > 0)                  # ★ 出来高除外（rules.md 第3章#4）
                & (pl.col("vol_ma20").is_not_null())
                & (pl.col("Volume") > pl.col("vol_ma20") * cfg["volume_multiplier"])
                & (
                    (pl.col("Close") - pl.col("Close").shift(1))
                    / pl.col("Close").shift(1)
                    >= cfg["price_change_min_pct"] / 100
                )
                & (
                    # ★ 上ヒゲ判定: 分母0（十字線）を保護 → 十字線は陽線条件で既に除外済
                    pl.when(pl.col("Close") != pl.col("Open"))
                    .then(
                        (pl.col("High") - pl.col("Close"))
                        / (pl.col("Close") - pl.col("Open"))
                        <= cfg["max_upper_shadow_ratio"]
                    )
                    .otherwise(False)
                )
                & (
                    (pl.col("Close") - pl.col("high_252"))
                    / pl.col("high_252")
                    <= cfg["max_distance_from_breakout_pct"] / 100
                )
                # ★ 時価総額フィルタ（rules.md 第3章#2）: 実運用時のみ有効
                # BT時は universe.csv で事前フィルタ済み、market_cap列がない場合はスキップ
                & (
                    pl.col("market_cap").is_null()
                    | (pl.col("market_cap") >= scfg["market_cap_min"])
                )
                # ★ 決算リスク: エントリー予定日からbuffer_days日以内に決算×
                & (
                    pl.col("next_earnings_date").is_null()
                    | (
                        (pl.col("next_earnings_date") - pl.col("Date")).dt.total_days()
                        >= cfg.get("earnings_buffer_days", 7)
                    )
                )
            ).fill_null(False).alias("signal"),
        )
        return signals

    def check_exits(
        self,
        positions: list[Position],
        market_data: dict[str, pl.DataFrame],
    ) -> list[ExitSignal]:
        """実運用時のエグジット判定。
        優先度: ①損切り > ②利確/トレーリング > ③決算跨ぎ > ④タイムストップ

        ※ 各Positionの highest_price / lowest_price 更新はこのメソッド内で行う。
        ※ half_taken フラグで二重利確を防止。
        ※ stop_loss_hit フラグでストップ安時の翌日決済を管理。

        market_data の構造:
            key = symbol, value = pl.DataFrame(Date, Open, High, Low, Close, Volume)
            ※ 直近数日分のデータを含む（dailyルーティンで取得済み）。
            ※ 最新行 = 処理対象日（当日）。
        """
        results: list[ExitSignal] = []
        for pos in positions:
            df = market_data[pos.symbol]
            # ★ 最新日（最終行）を取得。営業日カレンダー不要。
            # market_data は dailyルーティンで当日までのデータを既に取得済み。
            today = df[-1]
            today_date: datetime.date = today["Date"][0]
            price: float = today["Close"][0]
            prev_close: float = df[-2]["Close"][0] if len(df) >= 2 else price  # ★ 前日終値

            # ① 損切り（ストップ安スキップ対応）— LONG/SHORT 双対応
            if pos.direction == Direction.LONG:
                sl_hit = price <= pos.entry_price * (1 - self.exit_cfg["stop_loss_pct"] / 100)
            else:  # SHORT: 株価上昇 = 損失
                sl_hit = price >= pos.entry_price * (1 + self.exit_cfg["stop_loss_pct"] / 100)
            if sl_hit:
                if self._is_stop_limit(price, prev_close, pos.direction):
                    # ★ ストップ安で約定不能 → フラグ立てて持ち越し
                    pos.stop_loss_hit = True
                    continue
                results.append(ExitSignal(
                    symbol=pos.symbol, date=today_date,
                    reason=ExitReason.STOP_LOSS, price=price, quantity=pos.quantity,
                ))
                continue

            # ★ ストップ安持ち越し → 翌日寄付で無条件成行決済
            if pos.stop_loss_hit:
                pos.stop_loss_hit = False
                results.append(ExitSignal(
                    symbol=pos.symbol, date=today_date,
                    reason=ExitReason.STOP_LOSS, price=price, quantity=pos.quantity,
                ))
                continue

            # ② 利確 + トレーリング
            if pos.direction == Direction.LONG:
                pos.highest_price = max(pos.highest_price, price)
            else:  # SHORT
                pos.lowest_price = min(pos.lowest_price, price)
            trailing_pct = self._get_trailing_pct(pos)

            # ★ TP判定もLONG/SHORT双対応
            if pos.direction == Direction.LONG:
                tp_hit = price >= pos.entry_price * (1 + self.exit_cfg["take_profit_pct"] / 100)
            else:  # SHORT: 株価下落 = 利益
                tp_hit = price <= pos.entry_price * (1 - self.exit_cfg["take_profit_pct"] / 100)
            if not pos.half_taken and tp_hit:
                half_qty = pos.quantity // 2
                if half_qty > 0:
                    pos.half_taken = True
                    # ★ メモリ上の quantity を即時更新（後続の trailing 判定が正確に）
                    pos.quantity -= half_qty
                    results.append(ExitSignal(
                        symbol=pos.symbol, date=today_date,
                        reason=ExitReason.TAKE_PROFIT, price=price, quantity=half_qty,
                    ))
                # 残りはトレーリング継続

            if pos.half_taken:
                if pos.direction == Direction.LONG:
                    trailing_hit = price <= pos.highest_price * (1 - trailing_pct / 100)
                else:  # SHORT
                    trailing_hit = price >= pos.lowest_price * (1 + trailing_pct / 100)
                if trailing_hit:
                    # ★ 残り全数量を決済（TP後の pos.quantity は既に減算済み）
                    remaining = pos.quantity
                    if remaining > 0:
                        results.append(ExitSignal(
                            symbol=pos.symbol, date=today_date,
                            reason=ExitReason.TRAILING_STOP, price=price, quantity=remaining,
                        ))

            # ③ ★ 決算跨ぎ（保有中の決算前日判定）
            if pos.next_earnings_date:
                days_to_er = (pos.next_earnings_date - today_date).days
                if days_to_er == 1:
                    gain_pct = (price - pos.entry_price) / pos.entry_price * 100
                    if gain_pct < 10.0:
                        results.append(ExitSignal(
                            symbol=pos.symbol, date=today_date,
                            reason=ExitReason.EARNINGS, price=price, quantity=pos.quantity,
                        ))
                        continue

            # ④ タイムストップ（暦日で計算。60日 ≒ 42営業日）
            # TODO: 営業日カレンダー導入後は bdays に切替
            holding_days = (today_date - pos.entry_date).days
            gain_pct = (price - pos.entry_price) / pos.entry_price * 100
            if holding_days >= self.exit_cfg["time_stop_days"] and gain_pct < self.exit_cfg["time_stop_min_gain_pct"]:
                results.append(ExitSignal(
                    symbol=pos.symbol, date=today_date,
                    reason=ExitReason.TIME_STOP, price=price, quantity=pos.quantity,
                ))

        return results

    def _is_stop_limit(self, current_price: float, prev_close: float, direction: Direction) -> bool:
        """★ ストップ安/ストップ高判定（LONG/SHORT 双対応）

        LONG: 前日終値に対して一定割合以上の下落 = 下値制限到達（ストップ安）
        SHORT: 前日終値に対して一定割合以上の上昇 = 上値制限到達（ストップ高）

        Args:
            current_price: 当日終値（または現在値）
            prev_close: 前日終値（market_data から取得）
        """
        if prev_close <= 0:
            return False
        if direction == Direction.LONG:
            daily_decline = (prev_close - current_price) / prev_close
        else:  # SHORT: 株価上昇 = 損失 → ストップ高判定
            daily_decline = (current_price - prev_close) / prev_close
        threshold = self.exit_cfg.get("stop_limit_decline_pct", 7.0) / 100
        return daily_decline >= threshold

    def _get_trailing_pct(self, pos: Position) -> float:
        """利益成長に応じてトレーリング幅をスライド
        trailing_stop_range[0]=5%〜[1]=10%の間で、
        利益が大きいほど広いトレーリングを許容。
        ★ LONG/SHORT 双対応: gain の計算方向を切替。
        """
        if pos.direction == Direction.LONG:
            gain = (pos.highest_price - pos.entry_price) / pos.entry_price
        else:  # SHORT: 価格下落 = 利益
            gain = (pos.entry_price - pos.lowest_price) / pos.entry_price
        pct_range = self.exit_cfg["trailing_stop_range"]
        # gain 0%→pct_range[0], gain 30%+→pct_range[1]
        t = min(gain / 0.3, 1.0)
        return pct_range[0] + t * (pct_range[1] - pct_range[0])

    def should_trade(self, market_data: pl.DataFrame) -> MarketCondition:
        """日経平均ベースの市場環境判定
        volatility_source に応じてVIまたはHVを参照。
        VIデータがnullの場合（2023年以前）はHVにフォールバック。
        """
        cfg = self.market_cfg
        close = market_data["Close"]
        sma200 = close.rolling_mean(cfg["trend_ma_period"])

        recent_high = close.rolling_max(252)
        decline_pct = (recent_high - close) / recent_high * 100

        ok_trend = close.last() > sma200.last()
        ok_decline = decline_pct.last() < cfg["max_decline_from_high_pct"]

        # ★ ボラティリティ判定: VI or HV 切替
        ok_vol = self._check_volatility(market_data, cfg)

        return MarketCondition.GREEN if (ok_trend and ok_decline and ok_vol) else MarketCondition.RED

    def _check_volatility(self, market_data: pl.DataFrame, cfg: dict) -> bool:
        """VI/HV 切替によるボラティリティチェック"""
        source = cfg.get("volatility_source", "vi")

        if source == "vi":
            vi_col = market_data["VI_Close"]
            latest_vi = vi_col[-1]
            if latest_vi is None or pl.Series([latest_vi]).is_null()[0]:
                # VIデータ欠損時 → HVにフォールバック
                return self._check_volatility_hv(market_data, cfg)
            return latest_vi < cfg["max_vix"]
        else:
            return self._check_volatility_hv(market_data, cfg)

    def _check_volatility_hv(self, market_data: pl.DataFrame, cfg: dict) -> bool:
        """HVによるボラティリティチェック
        ★ HV20がnull（最初19行のデータ不足）の場合はGREEN扱い（市場を閉じない）。
        """
        hv = market_data["HV20"]
        latest_hv = hv[-1]
        if latest_hv is None or pl.Series([latest_hv]).is_null()[0]:
            return True  # データ不足時はGREEN扱い
        return latest_hv < cfg.get("hv_threshold", 25.0)

    def calculate_size(self, capital: float, entry_price: float, stop_loss: float) -> int:
        """2%リスクルール（最優先）× 20%上限 × 10%下限
        LONG/SHORT 両対応。損切り幅の正負を吸収。
        """
        risk_amount = capital * self.risk_cfg["max_portfolio_risk_pct"] / 100
        loss_per_share = abs(entry_price - stop_loss)  # ★ abs で LONG/SHORT 両対応
        if loss_per_share <= 0:
            return 0
        shares_by_risk = int(risk_amount / loss_per_share)
        shares_by_cap = int(capital * self.risk_cfg["max_position_pct"] / 100 / entry_price)
        shares_by_min = int(capital * self.risk_cfg["min_position_pct"] / 100 / entry_price)
        result = max(0, min(shares_by_risk, shares_by_cap))
        # ★ 下限チェック: min未満ならエントリーしない（資金効率悪化防止）
        if result > 0 and result < shares_by_min:
            return 0
        return result
```

---

## Phase 4: backtest/

### `backtest/engine.py`

```python
class BacktestResult:
    """バックテスト結果コンテナ"""
    portfolio: vbt.Portfolio
    trades: pd.DataFrame
    equity_curve: pd.Series

class BacktestEngine:
    def __init__(
        self, strategy: Strategy, config: dict,
        pipeline: DataPipeline,  # ★ 指標計算パイプライン
    ) -> None: ...

    def run(
        self,
        data: dict[str, pl.DataFrame],
        start: str,
        end: str,
    ) -> BacktestResult:
        """メイン実行
        1. DataPipeline.add_features() で各銘柄に指標計算
           （high_252, vol_ma20, is_new_high, next_earnings_date 付加）
        2. 各銘柄のPolars DFに対して strategy.generate_signals(df) を呼ぶ
        3. 結果を symbol列付きで収集
        4. 銘柄×日付の wide フォーマットに pivot
           （行=全日付のunion, 列=銘柄, 値=Close/signal）
        5. .to_pandas() で vectorbt に渡す
        6. vbt.Portfolio.from_signals() でポートフォリオ構築

        ★ next_open 執行（T日終値判定→T+1日始値執行）の実現方法:
        entry_signals は「T日の終値で判定」された配列。
        実際の約定価格は T+1日の始値（Open）。
        実装方針:
          - signal 配列を1日 shift(1) して、T+1日の行にTrueが来るようにする。
          - 約定価格には Open を使用（vectorbt に open=pd.DataFrame を渡す）。
          - これにより「T日Closeで判定 → T+1日Openで執行」を正確に再現。
          - signal.shift(1) で最初行がNaNになるが、fill_value=False で補完。
        config 設定: entry.execution = "next_open"（デフォルト）
          - "same_close" の場合は shift しない（対応不要だが将来拡張用）。
            ※ 注意: same_close はルックアヘッドバイアス（当日終値で判定→当日終値で約定）
            を含むため、バックテストの信頼性が低下する。研究用途のみを想定。

        ★ トレーリングストップのBT/実運用一致化:
        vectorbt は vbt.Portfolio.from_signals() の stop_loss / trailing_stop
        で対応する。ただし vectorbt の trailing_stop は「最高値からの下落率」
        固定のため、スライド式（5%→10%）は自前で signal 配列として渡す必要がある。

        方針: BT でも check_exits と同一ロジックのシグナル配列を事前計算し、
        それを from_signals(exit_signals=...) に渡す。
        これにより実運用とBTのエグジットロジックを完全一致させる。

        ※ ただし vectorbt には「半分利確」概念がないため、
        半分利確は別途 trades の分割で対応する（report生成時に集計）。

        ★ exit_signals 事前計算の具体的アルゴリズム:
        実運用の check_exits は「1日分・1ポジションずつ」判定するが、
        BT では全期間・全銘柄を一括で計算する必要がある。
        以下のベクター化アプローチで実装する:

        1. **fixed_stop_loss**: Close <= entry_price * (1 - stop_loss_pct/100)
           - entry_price はシグナル発生日の Close（wide形式の各列で最初のTrue行）
           - クロージャー上の exit_signal として事前計算

        2. **take_profit_half**: Close >= entry_price * (1 + take_profit_pct/100)
           - 発火後、その銘柄の残りポジションに trailing を適用
           - vectorbt では2つの独立ポートフォリオ（半分・残り）として扱う

        3. **trailing_stop**: 半分利確後のみ有効
           - highest_price = cummax(Close)（エントリー以降）
           - trailing_pct = _get_trailing_pct(gain) を各日で計算
           - Close <= highest_price * (1 - trailing_pct/100)

        4. **time_stop**: (Date - entry_date).dt.total_days() >= time_stop_days
           AND gain < time_stop_min_gain_pct

        ※ 実装の都合上、sliding trailing は簡略化して固定値（range中間値）
           を使うか、gain ベースの配列を事前計算して各日で評価する。
           ★ 方針決定: gainベースの配列事前計算を採用。以下の手順で実装する。

           手順（銘柄ごと / wide形式の列ごと）:
           a. エントリー行（signal=True の最初の行）の entry_price を取得
           b. エントリー以降の cummax(Close) を highest_price とする
           c. 各行の gain = (highest_price - entry_price) / entry_price
           d. 各行の trailing_pct = _get_trailing_pct(gain) をベクター計算
              （gain 0%→range[0], gain 30%+→range[1] の線形補間）
           e. trailing_hit = Close <= highest_price * (1 - trailing_pct/100)
           f. take_profit_hit の行以降のみ trailing を有効化
              （take_profit_hit 以前は trailing 無効）

           ※ SHORT の場合は cummin / gain方向反転 / trailing_hit の不等号反転。
           ※ 利確後の残ポジション数の管理は report 側で集計（vectorbt制限）。
        """

    def _pivot_signals(
        self, signals: list[pl.DataFrame],
    ) -> pd.DataFrame:
        """複数銘柄のシグナルを wide フォーマットに変換
        各DFは {Date, signal} 列を持つ → {symbol} 列として結合
        ★ 全銘柄のDateの和集合（outer join）を取る。
        日付が揃っていない銘柄同士でも欠損をNaNで補完。
        """

class OOSOptimizer:
    """インサンプル/アウトオブサンプル分割による過最適化防止"""

    def __init__(
        self,
        is_start: str, is_end: str,      # インサンプル期間
        oos_start: str, oos_end: str,    # アウトオブサンプル期間
    ) -> None: ...

    def validate(
        self,
        strategy: Strategy,
        data: dict[str, pl.DataFrame],   # ★ dict 型（str ではない）
        best_params: dict,
    ) -> BacktestResult:
        """最適パラメータをOOS期間で検証"""
```

### `backtest/analyzer.py`

```python
class AnalysisReport:
    """バックテスト分析結果"""
    total_return: float
    cagr: float
    max_drawdown: float
    sharpe_ratio: float
    sortino_ratio: float
    win_rate: float
    profit_factor: float
    payoff_ratio: float
    total_trades: int
    avg_holding_days: float
    avg_win: float
    avg_loss: float

class BacktestAnalyzer:
    def analyze(self, result: BacktestResult) -> AnalysisReport:
        """vbt.Portfolio から統計指標を抽出"""

    def check_kpi(self, report: AnalysisReport, targets: dict) -> dict[str, bool]:
        """KPIターゲット（PF≥2.0, DD≤-15%, WinRate 40-45%, Payoff≥2.5）の達成判定"""
```

### `backtest/optimizer.py`

```python
class OptimizationResult:
    best_params: dict
    all_results: list[dict]

class ParamOptimizer:
    def grid_search(
        self,
        strategy_cls: type[Strategy],
        base_config: dict,
        data: dict[str, pl.DataFrame],
        param_grid: dict[str, list],
        metric: str = "sharpe_ratio",
    ) -> OptimizationResult:
        """パラメータグリッドサーチ（IS期間のみ）
        各パターンでバックテスト実行 → metric順でソート
        """

    def grid_search_with_oos(
        self,
        strategy_cls: type[Strategy],
        base_config: dict,
        data: dict[str, pl.DataFrame],
        param_grid: dict[str, list],
        is_range: tuple[str, str],
        oos_range: tuple[str, str],
    ) -> tuple[OptimizationResult, BacktestResult | None]:
        """IS最適化 → OOS検証を一括実行"""
```

### `backtest/report.py`

```python
class ReportGenerator:
    def __init__(self, template_dir: str = "backtest/templates") -> None:
        """テンプレートディレクトリを指定。Jinja2 で .html.j2 を検索。"""

    def generate_html(
        self, analysis: AnalysisReport, result: BacktestResult, output_path: str,
    ) -> str:
        """HTMLレポート生成（Jinja2 + Plotly）
        含む:
          - サマリー統計テーブル
          - エクイティカーブ
          - ドローダウンチャート
          - 月次リターンヒートマップ
          - 取引一覧
          - KPI達成判定

        テンプレート構成:
          backtest/templates/
          ├── base.html.j2          # 共通レイアウト（ヘッダ・フッタ・CSS）
          ├── summary_section.html.j2  # KPIテーブル・統計値
          └── chart_section.html.j2    # Plotlyチャート埋め込み
        """
```

---

## Phase 5: portfolio/ + notifier/

### `portfolio/database.py`

```python
class PortfolioDB:
    def __init__(self, db_path: str) -> None:
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._ensure_schema_version()
        self._create_tables()

    def _ensure_schema_version(self) -> None:
        """PRAGMA user_version でスキーマバージョン管理
        将来のスキーマ変更時にバージョンアップ & マイグレーションを行う。
        """

    def _create_tables(self) -> None:
        """DDL — CREATE TABLE IF NOT EXISTS で冪等性を担保

        positions:
          code TEXT PK
          entry_date TEXT
          avg_price REAL
          quantity INTEGER
          stop_loss REAL
          direction TEXT  -- LONG/SHORT
          strategy_name TEXT
          highest_price REAL
          lowest_price REAL
          half_taken INTEGER DEFAULT 0
          stop_loss_hit INTEGER DEFAULT 0   -- ★ ストップ安スキップフラグ
          next_earnings_date TEXT           -- ★ 次回決算発表日（null可）
          sector TEXT

        trades:
          id INTEGER PK AUTOINCREMENT
          code TEXT
          side TEXT        -- BUY/SELL/SHORT/COVER
          date TEXT
          price REAL
          quantity INTEGER
          pnl REAL
          reason TEXT       -- SL/TP/TS/Time/ER
          strategy_name TEXT  -- ★ 戦略名（週次レビューで戦略別損益集計に使用）

        daily_pnl:
          date TEXT PK
          total_assets REAL
          cash REAL
          position_value REAL
        """

    def open_position(self, pos: Position) -> None:
        """★ highest_price, lowest_price は entry_price で初期化して保存"""

    def close_position(
        self,
        symbol: str,
        exit_price: float,
        reason: ExitReason,
        quantity: int | None = None,
    ) -> float:
        """部分決済対応。quantity=Noneなら全決済。損益を返す。
        部分決済時: quantity を減算して更新。全決済時: レコード削除。"""

    def get_open_positions(self) -> list[Position]: ...

    def update_position(self, symbol: str, **fields) -> None:
        """汎用フィールド更新。check_exits 後のDB永続化に使用。
        対応フィールド: stop_loss, highest_price, lowest_price,
                        half_taken, stop_loss_hit, quantity, next_earnings_date
        ※ cmd_daily の check_exits → ループ後に一括で呼出:
            for pos in updated_positions:
                db.update_position(pos.symbol,
                    highest_price=pos.highest_price,
                    lowest_price=pos.lowest_price,
                    half_taken=pos.half_taken,
                    stop_loss_hit=pos.stop_loss_hit,
                    quantity=pos.quantity,
                )
        """

    def record_daily_pnl(self, date, total, cash, pos_value) -> None:
        """日次PnL記録 — dailyルーティンの最後に必ず実行"""

    def get_weekly_trades(self) -> list[dict]:
        """週次レビュー用: 直近1週間の取引一覧"""
```

### `portfolio/position.py`

```python
class PositionManager:
    def __init__(self, db: PortfolioDB, config: dict) -> None: ...

    def can_open(self, new_sector: str, capital: float) -> bool:
        """新規ポジション可能か判定
        - 現在保有数 < max_positions (5)
        - 同セクター合計 < max_sector_pct (30%)
        - ポジションサイズ > min_position_pct (10%)
        """

    def get_sector_exposure(self) -> dict[str, float]:
        """セクター別エクスポージャー取得"""
```

### `portfolio/tracker.py`

```python
class PnLTracker:
    def __init__(self, db: PortfolioDB) -> None: ...

    def record_trade(
        self, position: Position, exit_signal: ExitSignal,
    ) -> float:
        """取引を記録し、損益を返す"""

    def calc_total_pnl(self) -> float:
        """未実現+実現損益の合計"""

    def generate_weekly_report(self) -> str:
        """週次レビュー用レポート生成"""
```

### `notifier/base.py`

```python
from core.interfaces import Notifier

class ConsoleNotifier(Notifier):
    def send(self, title: str, message: str) -> None:
        """ターミナルにフォーマット出力"""
```

### `notifier/discord.py`

```python
from core.interfaces import Notifier

class DiscordNotifier(Notifier):
    def __init__(self, webhook_url: str) -> None: ...

    def send(self, title: str, message: str) -> None:
        """Discord webhookにEmbed形式で送信"""
```

---

## Phase 6: main.py + tests/

### `main.py`

```python
def cli() -> None:
    """argparse ベースCLI
    python main.py <command> [options]

    Commands:
      daily           日次ルーティン
      weekly-review   週次レビュー
      backtest        バックテスト
      optimize        パラメータ最適化
      portfolio       ポートフォリオ状況
      strategies      利用可能戦略一覧
      notify          通知テスト
    """

def cmd_daily(args) -> None:
    """日次ルーティン（daily/backtest 同一パス: Parquet → pipeline → signals）

    ★ データフロー（Phase 6.5 再定義後）:
        universe.csv → DataStore.parquet → pipeline → strategy（daily/backtest同一パス）
                                                    ↓
                                          fundamentals.parquet ─→ left_join

    ★ 内部処理順:
        1. universe.csv 読込（code + ".T" で symbol 生成）
        2. DataStore.get_ohlcv_batch("yahoo", symbols, start, end) → OHLCV取得
        3. fundamentals join: code列で "7203.T" と "7203" を解決
           df_ohlcv → .str.replace(".T$") → code列追加
           → store.get_fundamentals_batch(codes) → left_join
        4. DataPipeline.add_features() → 指標計算（rolling window）
        5. 市場環境データ構築（n225 + VI）
        6. strategy.should_trade(market_data) → MarketCondition
        7. strategy.generate_signals(df_feat) → 本日シグナル表示

    ★ 戦略YAMLパス解決ルール:
        strategy_name = args.strategy（例: "new_high"）
        yaml_path = f"config/strategies/{strategy_name}.yaml"
        → Path(yaml_path).exists() チェック → FileNotFoundError
        → yaml.safe_load(Path(yaml_path).read_text()) でdict化
        → get_strategy(strategy_name, strategy_config) に渡す

    ★ fundamentals join は main.py で行う（pipeline は指標計算に特化。関心分離）
        fundamentals.parquet 未存在時 → fill_null で market_cap フィルタ実質スキップ（警告表示）

    ★ データ取得順:
        a. 日経平均 + b. 日経VI → should_trade判定
        GREEN時: c. universe全OHLCV → generate_signals → 本日シグナル表示
        RED時: シグナル生成なし（エグジット管理は portfolio 別ルート）
    """

def cmd_backtest(args) -> None:
    """1. YAML読込 → 2. universe.csv読込 → 3. DataStore からデータ取得
    4. fundamentals join (rename "symbol"→"code" → on="code" left_join)
    5. per-symbol dict 分割 → 6. pipeline + engine → analyzer → report

    ★ データフロー:
        DataStore.get_ohlcv_batch("yahoo", symbols, start, end)
        → code列追加(symbolから".T"除去)
        → DataStore.get_fundamentals_batch(codes) → rename+left_join
        → per-symbol dict {symbol: pl.DataFrame}
        → engine.run(data, start, end) → vectorbt Portfolio

    ★ 注意: 不足データの自動取得は行わない。
       ユーザーは事前に `fetch-data` で全データ取得必須。
       不足時は ERROR 表示で早期 return。
    """

def cmd_optimize(args) -> None:
    """1. param_grid構築 → 2. optimizer.grid_search_with_oos
    3. IS/OOS結果比較 → 4. 最適パラメータ出力

    ★ --range パース仕様:
        CLI例: --param entry.volume_multiplier --range 1.0-3.0 --step 0.5
        パース: "1.0-3.0" → (start=1.0, end=3.0, step=args.step or 0.5)
        → np.arange(start, end + step/2, step) でリスト生成
        → param_grid = {"entry.volume_multiplier": [1.0, 1.5, 2.0, 2.5, 3.0]}
        --step 未指定時のデフォルト: (end - start) / 10
    """
```

### `strategies/__init__.py`

```python
"""戦略モジュール初期化。
@register デコレータを各戦略ファイルが使用するため、
main.py 起動時に全戦略モジュールを import してレジストリに登録する。
※ list_strategies / get_strategy は core.registry から直接 import すること。
   ここでは再exportしない（混乱防止）。
"""

def load_all() -> None:
    """全戦略モジュールを遅延importして @register を実行。
    main.py の起動時に1度だけ呼ぶ。
    """
    from strategies import new_high  # noqa: F401
    # from strategies import new_low  # Phase 7
```

### `strategies/_template.py`

```python
"""新戦略テンプレート — 複製して実装する。
使用手順:
  1. cp strategies/_template.py strategies/my_strategy.py
  2. cp config/strategies/new_high.yaml config/strategies/my_strategy.yaml
  3. TODO 部分を実装
  4. @register("my_strategy") を付与
  5. strategies/__init__.py の load_all() に import 追加
  6. python main.py daily --strategy my_strategy
"""
import polars as pl
from core.registry import register
from core.interfaces import Strategy
from core.models import (
    Signal, ExitSignal, Position, MarketCondition, Direction, ExitReason,
)

@register("template")  # TODO: 戦略名に変更
class TemplateStrategy(Strategy):
    name = "template"  # TODO: 戦略名に変更

    def __init__(self, config: dict) -> None:
        self.config = config

    def generate_signals(self, df: pl.DataFrame) -> pl.DataFrame:
        """TODO: エントリーシグナル生成。Date, symbol, signal の3列を返す。"""
        return df.select(
            pl.col("Date"),
            pl.col("symbol"),
            pl.lit(False).alias("signal"),
        )

    def check_exits(
        self, positions: list[Position], market_data: dict[str, pl.DataFrame],
    ) -> list[ExitSignal]:
        """TODO: 実運用時のエグジット判定。"""
        return []

    def should_trade(self, market_data: pl.DataFrame) -> MarketCondition:
        """TODO: 市場環境判定。"""
        return MarketCondition.GREEN

    def calculate_size(self, capital: float, entry_price: float, stop_loss: float) -> int:
        """TODO: ポジションサイズ計算。"""
        return 0
```

### エッジケース・エラーハンドリング

```python
# --- cmd_daily / cmd_backtest 共通の防御的処理 ---

def cmd_daily(args) -> None:
    # ...
    # ★ kabutan 新高値リストが空の場合
    candidates = scraper.get_new_high_stocks(today)
    if candidates.is_empty():
        notifier.send("日次レポート", "本日の新高値候補なし。エントリー見送り。")
        # ★ return しない！保有ポジションの check_exits は継続する。
        #    以降の check_exits → portfolio更新 → daily_pnl記録 のフローに進む。
    else:
        # ... generate_signals → エントリー処理 ...

def cmd_backtest(args) -> None:
    # ...
    # ★ universe.csv 不在・空の場合
    universe_path = config["backtest"]["universe"]
    if not Path(universe_path).exists():
        raise FileNotFoundError(f"Universe file not found: {universe_path}")
    universe = pl.read_csv(universe_path)
    if universe.is_empty():
        raise ValueError(f"Universe file is empty: {universe_path}")
```

### `tests/conftest.py`

```python
import pytest
import polars as pl

@pytest.fixture
def sample_ohlcv() -> pl.DataFrame:
    """テスト用50日分のOHLCVデータ
    特徴:
      - 日1〜30: 1000円で横ばい
      - 日31: 1030円に急騰（新高値更新、出来高急増）
      - 日32〜50: 1050円まで上昇
      - vol_ma20 と high_252 は事前計算済み
      - ルックアヘッドバイアス対策済み（shift(1)）
      - next_earnings_date カラムあり（一部null）
      - sector カラムあり
    """

@pytest.fixture
def sample_multi_ohlcv() -> dict[str, pl.DataFrame]:
    """テスト用3銘柄のOHLCVデータ
    銘柄A: 新高値ブレイク成功パターン
    銘柄B: 新高値ブレイク「だまし」パターン（上ヒゲ長・出来高不足）
    銘柄C: 平常パターン（新高値なし）
    """

@pytest.fixture
def sample_positions() -> list[Position]:
    """テスト用ポジションデータ
    ★ highest_price = entry_price, stop_loss_hit = False で初期化済み
    ★ next_earnings_date を含むバリエーションあり
    """

@pytest.fixture
def sample_market_data() -> pl.DataFrame:
    """テスト用市場データ（should_trade用）
    カラム: Date, Close, VI_Close, HV20
    """
```

### テストケース一覧

#### `tests/test_core/test_models.py`
```
test_signal_frozen              # Signalの不変性（代入でエラー）
test_exit_signal_frozen         # ExitSignalの不変性
test_position_mutable           # Positionの変更可能
test_position_half_taken        # half_takenデフォルトFalse
test_position_stop_loss_hit     # stop_loss_hitデフォルトFalse
test_position_initialization    # highest/lowestがentry_priceで初期化される
```

#### `tests/test_core/test_registry.py`
```
test_register_and_get           # 登録→取得
test_get_unknown                # 未登録戦略でValueError
test_list_strategies            # 一覧取得
```

#### `tests/test_strategies/test_new_high.py`
```
test_generate_signals_basic            # 基本シグナル生成（sample_multi_ohlcvのAでTrue）
test_generate_signals_no_volume        # 出来高不足 → False
test_generate_signals_bearish          # 陰線 → False
test_generate_signals_too_far          # ブレイク+5%超 → False
test_generate_signals_no_high          # 新高値なし → False
test_generate_signals_high_252_null    # ★ high_252=null（最初252日間）→ False
test_generate_signals_earnings_soon    # ★ 決算7日以内 → False
test_generate_signals_earnings_null    # ★ 決算日null → 通過（制約なし）
test_check_exits_stop_loss             # -8% → STOP_LOSS
test_check_exits_stop_limit_skip       # ★ ストップ安 → stop_loss_hit=True（当日は決済しない）
test_check_exits_stop_limit_next_day   # ★ stop_loss_hit=True → 翌日寄付でSTOP_LOSS
test_check_exits_take_profit           # +20% → TAKE_PROFIT（半分）
test_check_exits_no_double_tp          # half_taken=True → 二重利確なし
test_check_exits_trailing              # TP後 トレーリング発動 → TRAILING_STOP
test_check_exits_earnings_straddle     # ★ 決算前日 + 含み益<10% → EARNINGS
test_check_exits_earnings_profit_ok    # ★ 決算前日 + 含み益≥10% → 決済しない
test_check_exits_time_stop             # 60日経過 + 利益<10% → TIME_STOP
test_calculate_size_normal             # 通常計算
test_calculate_size_risk_limit         # 2%リスク上限
test_calculate_size_min_position       # ★ 下限未満 → 0（エントリー見送り）
test_calculate_size_zero_capital       # 資金ゼロ → 0
test_calculate_size_zero_loss          # 損切り幅0 → 0
test_should_trade_green                # GREEN
test_should_trade_red_vix              # VIX高騰 → RED
test_should_trade_red_hv               # ★ HV高騰 → RED（hv mode）
test_should_trade_vix_fallback_hv      # ★ VI=null → HVにフォールバック
test_should_trade_red_trend            # トレンド下 → RED
```

#### `tests/test_data/test_kabutan.py`
```
test_parse_ohlcv                   # /stock/kabuka モックHTMLからOHLCVパース（YY/MM/DD正規化）
test_parse_ohlcv_volume_column      # ★ cells[7]「売買高(株)」からVolume取得
test_parse_new_high_list           # 52週高値テーブルパース（table[2], ETF除外）
test_parse_ranking_table           # ★ 共通ランキングテーブルパース（cells[0][1][2][5][7][8][10][11][12]）
test_parse_year_high_pagination    # ★ 年初来高値ページネーション（page=1..N, has_next判定）
test_parse_stock_info              # ★ /stock/?code 基本情報パース（業種/時価総額/決算日）
test_parse_fundamentals            # 業績テーブルパース（div.fin_year_t0_d）
test_etf_filtering                 # ★ ETF/ETN除外（コード末尾英字パターン）
test_retry_on_429                  # 429時のリトライ
```

#### `tests/test_data/test_store.py`
```
test_store_save_and_get            # Parquet書込→単銘柄読込
test_store_batch_get               # ★ 複数銘柄一括読込
test_store_missing_symbols         # ★ 不足銘柄リスト検出
test_store_upsert                  # 重複排除（Date+symbol ユニーク）
test_store_fundamentals            # セクター/決算日の保存・取得
```

#### `tests/test_data/test_vi.py`  ★日経VI
```
test_parse_daily_csv               # 日経CSVパース（shift-jis, 著作権行除去）
test_parse_monthly_csv             # 月次CSVパース
test_vi_date_range                 # 指定期間フィルタ
test_vi_cache                      # キャッシュ保存/取得
```

#### `tests/test_data/test_pipeline.py`  ★DataPipeline
```
test_add_features_columns          # high_252, vol_ma20, is_new_high 付加
test_add_features_shift            # shift(1)で当日を含めない
test_add_features_null_handling    # null→False
test_market_data_columns           # Close, VI_Close, HV20 カラム確認
```

#### `tests/test_data/test_lookahead_bias.py`  ★ルックアヘッド検証
```
test_high_252_excludes_today       # 当日終値がhigh_252に含まれない
test_vol_ma20_excludes_today       # 当日出来高がvol_ma20に含まれない
test_shift_preserves_length        # shift(1)で行数は変わらない
```

#### `tests/test_backtest/test_engine.py`
```
test_engine_single_stock           # 単一銘柄バックテスト
test_engine_multi_stock            # 複数銘柄バックテスト（wide pivot + Date union確認）
test_engine_pipeline_integration   # ★ DataPipeline経由の指標計算→エンジン連携
test_exit_conditions_fire          # 損切り/利確が正しく発火
```

#### `tests/test_portfolio/test_database.py`
```
test_open_and_close                # ポジション開設→決済
test_open_initializes_trailing     # ★ highest/lowestがentry_priceで初期化
test_partial_close                 # 部分決済（半分利確）
test_wal_mode                      # WALモード有効化確認
test_concurrent_access             # 並行書き込みでロックなし
test_schema_version                # ★ PRAGMA user_version 確認
test_get_weekly_trades             # ★ 週次取引取得
```

---

