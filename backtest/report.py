"""backtest/report.py — HTMLレポート生成"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

import plotly.graph_objects as go
from plotly.utils import PlotlyJSONEncoder

from backtest.analyzer import AnalysisReport
from backtest.engine import BacktestResult


class ReportGenerator:
    """HTMLレポート生成（Jinja2 + Plotly）

    バックテスト結果を可視化したHTMLレポートを生成する。
    テンプレートディレクトリが見つからない場合は、ビルトイン
    テンプレート（HTML文字列埋め込み）にフォールバックする。
    """

    def __init__(self, template_dir: str | None = None) -> None:
        """初期化。

        Args:
            template_dir: Jinja2テンプレートディレクトリ（省略時は backtest/templates）
        """
        if template_dir is None:
            template_dir = str(Path(__file__).parent / "templates")

        self.template_dir = template_dir
        tp = Path(template_dir)
        if not tp.exists():
            raise FileNotFoundError(f"Template directory not found: {template_dir}")

    def generate_html(
        self,
        analysis: AnalysisReport,
        result: BacktestResult,
        output_path: str,
    ) -> str:
        """HTMLレポート生成。

        Args:
            analysis: 分析結果
            result: バックテスト結果
            output_path: 出力ファイルパス

        Returns:
            生成されたファイルパス
        """
        plots = self._generate_plots(analysis, result)
        html = self._render(analysis, plots)

        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")

        return str(path)

    def _generate_plots(
        self,
        analysis: AnalysisReport,
        result: BacktestResult,
    ) -> dict[str, str]:
        """Plotlyチャートを生成してJSONエンコード。

        Args:
            analysis: 分析結果
            result: バックテスト結果

        Returns:
            {chart_name: JSON string}
        """
        plots: dict[str, str] = {}

        # エクイティカーブ
        if result.equity_curve is not None and len(result.equity_curve) > 0:
            fig = go.Figure()
            fig.add_trace(go.Scatter(
                y=result.equity_curve.values,
                name="Equity",
                line=dict(color="blue", width=2),
            ))
            fig.update_layout(
                title="Equity Curve",
                xaxis_title="Time",
                yaxis_title="Portfolio Value",
                height=400,
            )
            plots["equity"] = json.dumps(fig, cls=PlotlyJSONEncoder)

        # ドローダウン
        if result.equity_curve is not None and len(result.equity_curve) > 0:
            eq = result.equity_curve
            peak = eq.expanding().max()
            dd = (eq - peak) / peak * 100
            fig = go.Figure()
            fig.add_trace(go.Scatter(
                y=dd.values, name="Drawdown",
                fill="tozeroy", line=dict(color="red", width=1),
            ))
            fig.update_layout(
                title="Drawdown",
                xaxis_title="Time",
                yaxis_title="Drawdown (%)",
                height=300,
            )
            plots["drawdown"] = json.dumps(fig, cls=PlotlyJSONEncoder)

        # 月次リターンヒートマップ
        if result.equity_curve is not None and len(result.equity_curve) > 1:
            eq = result.equity_curve
            try:
                monthly = eq.pct_change().dropna().resample("ME").apply(
                    lambda x: (1 + x).prod() - 1
                ) * 100
                if len(monthly) > 0:
                    years = sorted(set(d.year for d in monthly.index))
                    months_list = list(range(1, 13))
                    heat_data = []
                    for y in years:
                        row = []
                        for m in months_list:
                            key = pd.Timestamp(year=y, month=m, day=1) + pd.offsets.MonthEnd(0)
                            val = monthly.get(key, float("nan"))
                            row.append(val if not pd.isna(val) else 0.0)
                        heat_data.append(row)

                    fig = go.Figure(data=go.Heatmap(
                        z=heat_data,
                        x=[f"{m:02d}" for m in months_list],
                        y=[str(y) for y in years],
                        colorscale="RdYlGn",
                        zmid=0,
                        texttemplate="%{z:.1f}",
                    ))
                    fig.update_layout(
                        title="Monthly Returns (%)",
                        height=400,
                    )
                    plots["monthly"] = json.dumps(fig, cls=PlotlyJSONEncoder)
            except Exception:
                pass

        return plots

    def _render(self, analysis: AnalysisReport, plots: dict[str, str]) -> str:
        """HTMLテンプレートにデータを埋め込んでレンダリング。

        Args:
            analysis: 分析結果
            plots: PlotlyチャートJSON

        Returns:
            HTML文字列
        """
        try:
            from jinja2 import Environment, FileSystemLoader
            env = Environment(loader=FileSystemLoader(self.template_dir))
            template = env.get_template("report.html.j2")
            return template.render(
                analysis=analysis,
                plots=plots,
            )
        except Exception:
            # ビルトインテンプレートにフォールバック
            return self._build_inline_html(analysis, plots)

    def _build_inline_html(
        self, analysis: AnalysisReport, plots: dict[str, str],
    ) -> str:
        """ビルトインHTMLテンプレート（Jinja2不在時のフォールバック）。

        Args:
            analysis: 分析結果
            plots: PlotlyチャートJSON

        Returns:
            HTML文字列
        """
        import plotly

        equity_div = ""
        if "equity" in plots:
            fig = json.loads(plots["equity"])
            equity_div = plotly.offline.plot(
                fig, include_plotlyjs=False,
                output_type="div",
            )

        dd_div = ""
        if "drawdown" in plots:
            fig = json.loads(plots["drawdown"])
            dd_div = plotly.offline.plot(
                fig, include_plotlyjs=False,
                output_type="div",
            )

        monthly_div = ""
        if "monthly" in plots:
            fig = json.loads(plots["monthly"])
            monthly_div = plotly.offline.plot(
                fig, include_plotlyjs=False,
                output_type="div",
            )

        return f"""<!DOCTYPE html>
<html lang="ja">
<head><meta charset="utf-8"><title>Backtest Report</title>
<script src="https://cdn.plot.ly/plotly-latest.min.js"></script>
<style>
body {{ font-family: sans-serif; margin: 20px; }}
table {{ border-collapse: collapse; width: 100%; max-width: 800px; }}
th, td {{ border: 1px solid #ddd; padding: 8px; text-align: right; }}
th {{ background: #4CAF50; color: white; }}
.section {{ margin: 20px 0; }}
.kpi-pass {{ color: green; font-weight: bold; }}
.kpi-fail {{ color: red; font-weight: bold; }}
</style></head>
<body>
<h1>Backtest Report</h1>
<div class="section">
<h2>Summary</h2>
<table>
<tr><th>Metric</th><th>Value</th></tr>
<tr><td>Total Return</td><td>{analysis.total_return:.2f}%</td></tr>
<tr><td>CAGR</td><td>{analysis.cagr:.2f}%</td></tr>
<tr><td>Max Drawdown</td><td>{analysis.max_drawdown:.2f}%</td></tr>
<tr><td>Sharpe Ratio</td><td>{analysis.sharpe_ratio:.2f}</td></tr>
<tr><td>Sortino Ratio</td><td>{analysis.sortino_ratio:.2f}</td></tr>
<tr><td>Win Rate</td><td>{analysis.win_rate:.2f}%</td></tr>
<tr><td>Profit Factor</td><td>{analysis.profit_factor:.2f}</td></tr>
<tr><td>Payoff Ratio</td><td>{analysis.payoff_ratio:.2f}</td></tr>
<tr><td>Total Trades</td><td>{analysis.total_trades}</td></tr>
<tr><td>Avg Holding Days</td><td>{analysis.avg_holding_days:.1f}</td></tr>
<tr><td>Avg Win</td><td>{analysis.avg_win:.2f}</td></tr>
<tr><td>Avg Loss</td><td>{analysis.avg_loss:.2f}</td></tr>
</table>
</div>
<div class="section">{equity_div}</div>
<div class="section">{dd_div}</div>
<div class="section">{monthly_div}</div>
</body></html>"""
