# invest 📈

日本株における「新高値（52週高値）ブレイクアウト」を狙うモメンタム投資の自動化・支援システム。

## 特徴

- **自動スクリーニング**: 株探（kabutan）の新高値リスト→universe.csv自動追記（ウォッチリスト拡張）。yfinanceのOHLCVでシグナル生成（daily/backtest同一パス）。
- **バックテストエンジン**: vectorbt を使用し、過去データに基づいた戦略（利確・損切り・トレーリング）の優位性を検証。
- **感情の排除**: リスク管理（総資金の2%ルール）とエグジット（-8%損切り）を絶対遵守。

## セットアップ

```bash
git clone <repository_url> invest_system
cd invest_system
uv sync
python main.py --help
```

> **前提**: [uv](https://docs.astral.sh/uv/) がインストール済みであること（`curl -LsSf https://astral.sh/uv/install.sh | sh`）。
> Python 3.12+ が必要（uv が自動で管理）。

## CLI 実行イメージ

### 日次ルーティン（大引け後 15:30以降に実行）

```bash
$ python main.py fetch-data --type all       # 初回: 全データ取得（VI→index→kabutan→universe OHLCV）
$ python main.py fetch-data --type kabutan    # 日次: 新高値リスト→universe追記+fundamentals保存

$ python main.py daily --strategy new_high
[daily] Loading strategy: new_high
[daily] Strategy loaded: new_high
[daily] Market condition: GREEN

🔥 本日のブレイクアウト・エントリー候補 (3銘柄):
----------------------------------------------------------------------
コード | 銘柄名       | Close  | 252H高値 | 出来高倍率
----------------------------------------------------------------------
6890  | フェローテク   | 3,120  | 3,000    | 2.5x
7735  | SCREEN        | 12,450 | 12,000   | 1.8x
...
```

## 戦略の評価指標（KPIターゲット）

| 指標 | 目標値 |
|------|--------|
| プロフィットファクター (PF) | 2.0 以上（総利益が総損失の2倍） |
| 最大ドローダウン (Max DD) | -15.0% 以内（心理的限界ライン） |
| 勝率 (Win Rate) | 40%〜45%（勝率よりも「損小利大」を重視） |
| ペイオフレシオ | 2.5 以上 |

## プロジェクト構成

```
invest/
├── config/          # パラメータ設定 + 銘柄ユニバース(universe.csv) + 投資ルール
├── core/            # インターフェース・モデル・戦略レジストリ
├── data/            # 株価取得（スクレイピング/API）・日経VI・指標計算・Parquetストア
├── strategies/      # 売買ロジックと資金管理計算（プラグイン式）
├── backtest/        # vectorbt ベースの検証
├── portfolio/       # SQLiteベースのポジション管理
├── notifier/        # Discord等へのアラート
├── tests/           # テスト（全223 tests）
└── main.py          # CLI エントリーポイント
```

## 免責事項

本システムは学術的検証および個人的な投資支援を目的としており、特定の銘柄の売買を推奨するものではありません。実際の投資判断と損失の責任はすべて利用者自身に帰属します。
