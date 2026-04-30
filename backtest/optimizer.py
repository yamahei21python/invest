"""backtest/optimizer.py — パラメータ最適化"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

import polars as pl

from backtest.engine import BacktestEngine, BacktestResult
from data.pipeline import DataPipeline


@dataclass
class OptimizationResult:
    """最適化結果"""
    best_params: dict[str, Any] | None = None
    all_results: list[dict[str, Any]] = None


class ParamOptimizer:
    """パラメータグリッドサーチ"""

    def grid_search(
        self,
        strategy_cls: type,
        base_config: dict,
        data: dict[str, pl.DataFrame],
        param_grid: dict[str, list[Any]],
        metric: str = "total_return",
    ) -> OptimizationResult:
        """グリッドサーチ実行。

        Args:
            strategy_cls: 戦略クラス
            base_config: 基本設定
            data: {symbol: OHLCV} dict
            param_grid: {param_path: [values]}
            metric: 最適化指標名

        Returns:
            OptimizationResult
        """
        if not param_grid:
            return OptimizationResult(all_results=[])

        results: list[dict[str, Any]] = []
        pipeline = DataPipeline()

        # 全組み合わせ生成
        keys = list(param_grid.keys())
        values = list(param_grid.values())

        from itertools import product
        for combo in product(*values):
            config = deepcopy(base_config)
            params: dict[str, Any] = {}
            for key, val in zip(keys, combo):
                self._set_nested(config, key, val)
                params[key] = val

            try:
                strategy = strategy_cls(config)
                engine = BacktestEngine(strategy, config, pipeline)
                result = engine.run(data, "2000-01-01", "2099-12-31")

                metric_value = getattr(result, metric, 0.0)
                if isinstance(metric_value, (int, float)):
                    results.append({"params": params, "metric": metric_value})
            except Exception:
                results.append({"params": params, "metric": -999999.0})

        # 降順ソート
        results.sort(key=lambda r: r.get("metric", 0.0), reverse=True)
        best_params = results[0]["params"] if results else None

        return OptimizationResult(best_params=best_params, all_results=results)

    def grid_search_with_oos(
        self,
        strategy_cls: type,
        base_config: dict,
        data: dict[str, pl.DataFrame],
        param_grid: dict[str, list[Any]],
        is_range: tuple[str, str],
        oos_range: tuple[str, str],
    ) -> tuple[OptimizationResult, BacktestResult | None]:
        """IS最適化 → OOS検証を一括実行。

        Args:
            strategy_cls: 戦略クラス
            base_config: 基本設定
            data: {symbol: OHLCV} dict
            param_grid: {param_path: [values]}
            is_range: (start, end) インサンプル期間
            oos_range: (start, end) アウトオブサンプル期間
            同じ BacktestEngine を使用し、期間だけ変えて再実行する。

        Returns:
            (OptimizationResult, BacktestResult | None)
        """
        # IS最適化
        is_result = self.grid_search(strategy_cls, base_config, data, param_grid, metric="sharpe_ratio")

        # OOS検証
        oos_result: BacktestResult | None = None
        if is_result.best_params:
            oos_config = deepcopy(base_config)
            for key, val in is_result.best_params.items():
                self._set_nested(oos_config, key, val)

            try:
                strategy = strategy_cls(oos_config)
                pipeline = DataPipeline()
                engine = BacktestEngine(strategy, oos_config, pipeline)

                # OOS期間のみのデータで実行
                is_start, is_end = is_range
                oos_start, oos_end = oos_range

                # 全データでエンジン起動 → 期間フィルタはデータ側で実施
                filtered_data: dict[str, pl.DataFrame] = {}
                for symbol, df in data.items():
                    start_date = oos_start
                    end_date = oos_end
                    f = df.filter(
                        (pl.col("Date") >= start_date) & (pl.col("Date") <= end_date)
                    )
                    if not f.is_empty():
                        filtered_data[symbol] = f

                if filtered_data:
                    oos_result = engine.run(filtered_data, oos_start, oos_end)
            except Exception:
                pass

        return (is_result, oos_result)

    @staticmethod
    def _set_nested(config: dict, key: str, value: Any) -> None:
        """ドット区切りキーでネストしたdictに値を設定。

        Args:
            config: 設定dict（in-place変更）
            key: "entry.volume_multiplier" 形式
            value: 設定値
        """
        parts = key.split(".")
        d = config
        for part in parts[:-1]:
            if part not in d:
                d[part] = {}
            d = d[part]
        d[parts[-1]] = value


class OOSOptimizer:
    """インサンプル/アウトオブサンプル分割検証"""

    def __init__(
        self,
        is_start: str, is_end: str,
        oos_start: str, oos_end: str,
    ) -> None:
        """初期化。

        Args:
            is_start, is_end: インサンプル期間
            oos_start, oos_end: アウトオブサンプル期間
        """
        self.is_start = is_start
        self.is_end = is_end
        self.oos_start = oos_start
        self.oos_end = oos_end

    def validate(
        self,
        strategy_cls: type,
        data: dict[str, pl.DataFrame],
        best_params: dict,
    ) -> BacktestResult | None:
        """最適パラメータをOOS期間で検証。

        Args:
            strategy_cls: 戦略クラス
            data: {symbol: OHLCV} dict
            best_params: 最適パラメータ

        Returns:
            OOS期間のBacktestResult
        """
        config = {}
        for key, val in best_params.items():
            ParamOptimizer._set_nested(config, key, val)

        try:
            strategy = strategy_cls(config)
            pipeline = DataPipeline()
            engine = BacktestEngine(strategy, config, pipeline)

            # OOS期間フィルタ
            filtered_data: dict[str, pl.DataFrame] = {}
            for symbol, df in data.items():
                f = df.filter(
                    (pl.col("Date") >= self.oos_start)
                    & (pl.col("Date") <= self.oos_end)
                )
                if not f.is_empty():
                    filtered_data[symbol] = f

            if filtered_data:
                return engine.run(filtered_data, self.oos_start, self.oos_end)
        except Exception:
            pass
        return None
