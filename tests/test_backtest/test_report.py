"""Phase 4: backtest/report.py テスト"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from backtest.report import ReportGenerator
from backtest.analyzer import AnalysisReport


@pytest.fixture
def sample_analysis():
    return AnalysisReport(
        total_return=25.0,
        cagr=15.0,
        max_drawdown=-12.0,
        sharpe_ratio=1.8,
        sortino_ratio=2.5,
        win_rate=42.0,
        profit_factor=2.5,
        payoff_ratio=3.0,
        total_trades=50,
        avg_holding_days=30.0,
        avg_win=20000.0,
        avg_loss=-5000.0,
    )


@pytest.fixture
def sample_result():
    result = MagicMock()
    result.trades = pd.DataFrame({
        "Size": [100, 100],
        "Entry Price": [1000.0, 1000.0],
        "Exit Price": [1200.0, 900.0],
        "PnL": [20000.0, -10000.0],
        "Return": [0.2, -0.1],
    })
    result.equity_curve = pd.Series([1_000_000, 1_050_000, 1_100_000])
    return result


class TestReportGenerator:
    def test_init_default_template(self):
        gen = ReportGenerator()
        assert gen.template_dir is not None

    def test_init_custom_template(self, tmp_path):
        d = tmp_path / "templates"
        d.mkdir()
        gen = ReportGenerator(template_dir=str(d))
        assert gen.template_dir == str(d)

    def test_generate_html_basic(self, sample_analysis, sample_result, tmp_path):
        gen = ReportGenerator()
        output = tmp_path / "report.html"

        with patch.object(gen, "_render", return_value="<html>test</html>"):
            result_path = gen.generate_html(sample_analysis, sample_result, str(output))

        assert result_path == str(output)

    def test_generate_html_writes_file(self, sample_analysis, sample_result, tmp_path):
        gen = ReportGenerator()
        output = tmp_path / "test_report.html"

        with patch.object(gen, "_render", return_value="<html>content</html>"):
            gen.generate_html(sample_analysis, sample_result, str(output))

        assert Path(output).exists()
        content = Path(output).read_text()
        assert "<html>content</html>" in content

    def test_invalid_template_dir(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            ReportGenerator(template_dir=str(tmp_path / "nonexistent"))

    def test_generate_html_empty_trades(self, sample_analysis, tmp_path):
        result = MagicMock()
        result.trades = pd.DataFrame()
        result.equity_curve = pd.Series(dtype=float)

        gen = ReportGenerator()
        output = tmp_path / "empty.html"
        with patch.object(gen, "_render", return_value="<html>empty</html>"):
            gen.generate_html(sample_analysis, result, str(output))
        assert Path(output).exists()
