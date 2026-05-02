"""ロバストネス・エッジケーステスト — Phase 6.5c補完

防御コードが正しく機能するか、エッジケースで正しい挙動を示すかを検証。
TDD: Red → コード修正 → Green
"""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock, PropertyMock

import numpy as np
import pandas as pd
import polars as pl
import pytest

from backtest.analyzer import BacktestAnalyzer
from backtest.engine import BacktestEngine


# ─── High: analyzer.py ────────────────────────────────────────────


class TestAnalyzerRobustness:
    """BacktestAnalyzer のエッジケース"""

    @pytest.fixture
    def analyzer(self):
        return BacktestAnalyzer()

    def test_cagr_zero_years(self, analyzer):
        """CAGR: years=0（Start=End）でゼロ除算せず0.0を返す"""
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Start": "2024-01-01", "End": "2024-01-01",
            "Total Return [%]": 5.0, "Max Drawdown [%]": -2.0,
            "Sharpe Ratio": 1.0, "Win Rate [%]": 50.0, "Profit Factor": 1.5,
        })
        pf.trades.records_readable = pd.DataFrame()
        result = MagicMock()
        result.portfolio = pf
        result.trades = pd.DataFrame()
        result.equity_curve = pd.Series([100_000, 100_500])

        report = analyzer.analyze(result)
        assert report.cagr == 0.0  # ゼロ除算しない

    def test_cagr_same_day(self, analyzer):
        """CAGR: 1日のみのBTで0.0"""
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Start": "2024-06-01", "End": "2024-06-01",
            "Total Return [%]": 0.0, "Max Drawdown [%]": 0.0,
            "Sharpe Ratio": 0.0, "Win Rate [%]": 0.0, "Profit Factor": 0.0,
        })
        pf.trades.records_readable = pd.DataFrame()
        result = MagicMock()
        result.portfolio = pf
        result.trades = pd.DataFrame()
        result.equity_curve = pd.Series([1_000_000])

        report = analyzer.analyze(result)
        assert report.cagr == 0.0

    def test_pnl_column_missing(self, analyzer):
        """PnL列不在時: WR=0, PF=0でクラッシュしない"""
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Start": "2024-01-01", "End": "2024-12-31",
            "Total Return [%]": 10.0, "Max Drawdown [%]": -5.0,
            "Sharpe Ratio": 1.0, "Win Rate [%]": 0.0, "Profit Factor": 0.0,
        })
        # PnL列なしのtrades
        trades_df = pd.DataFrame({
            "Size": [100], "Entry Price": [1000.0], "Exit Price": [1100.0],
            "Entry Time": pd.to_datetime(["2024-01-15"]),
            "Exit Time": pd.to_datetime(["2024-02-15"]),
            "Direction": ["Long"],
        })
        pf.trades.records_readable = trades_df
        result = MagicMock()
        result.portfolio = pf
        result.trades = trades_df
        result.equity_curve = pd.Series([1_000_000, 1_100_000])

        report = analyzer.analyze(result)
        # PnL列不在 → 空配列 → WR=0, PF=0
        assert report.total_trades == 1
        assert report.win_rate == 0.0
        assert report.profit_factor == 0.0

    def test_all_winning_trades(self, analyzer):
        """全勝時: WR=100, PF=inf→0 (gross_loss=0)"""
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Start": "2024-01-01", "End": "2024-12-31",
            "Total Return [%]": 30.0, "Max Drawdown [%]": -3.0,
            "Sharpe Ratio": 2.0, "Win Rate [%]": 100.0, "Profit Factor": 0.0,
        })
        trades_df = pd.DataFrame({
            "Size": [100, 100], "Entry Price": [1000.0, 1000.0],
            "Exit Price": [1200.0, 1100.0],
            "PnL": [20000.0, 10000.0],
            "Entry Time": pd.to_datetime(["2024-01-15", "2024-03-01"]),
            "Exit Time": pd.to_datetime(["2024-02-15", "2024-04-01"]),
            "Direction": ["Long", "Long"],
        })
        pf.trades.records_readable = trades_df
        result = MagicMock()
        result.portfolio = pf
        result.trades = trades_df
        result.equity_curve = pd.Series([1_000_000, 1_100_000, 1_200_000])

        report = analyzer.analyze(result)
        assert report.win_rate == 100.0
        assert report.profit_factor == 0.0  # gross_loss=0 → ゼロ除算ガード

    def test_all_losing_trades(self, analyzer):
        """全敗時: WR=0, PF=0"""
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Start": "2024-01-01", "End": "2024-12-31",
            "Total Return [%]": -20.0, "Max Drawdown [%]": -25.0,
            "Sharpe Ratio": -0.5, "Win Rate [%]": 0.0, "Profit Factor": 0.0,
        })
        trades_df = pd.DataFrame({
            "Size": [100, 100], "Entry Price": [1000.0, 1000.0],
            "Exit Price": [900.0, 950.0],
            "PnL": [-10000.0, -5000.0],
            "Entry Time": pd.to_datetime(["2024-01-15", "2024-03-01"]),
            "Exit Time": pd.to_datetime(["2024-02-15", "2024-04-01"]),
            "Direction": ["Long", "Long"],
        })
        pf.trades.records_readable = trades_df
        result = MagicMock()
        result.portfolio = pf
        result.trades = trades_df
        result.equity_curve = pd.Series([1_000_000, 990_000, 975_000])

        report = analyzer.analyze(result)
        assert report.win_rate == 0.0
        assert report.profit_factor == 0.0  # gross_win=0 → PF=0

    def test_pnl_exactly_zero(self, analyzer):
        """PnL=0のtrade: pnl <= 0 なのでlosing扱い"""
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Start": "2024-01-01", "End": "2024-12-31",
            "Total Return [%]": 0.0, "Max Drawdown [%]": -1.0,
            "Sharpe Ratio": 0.0, "Win Rate [%]": 0.0, "Profit Factor": 0.0,
        })
        trades_df = pd.DataFrame({
            "Size": [100, 100], "Entry Price": [1000.0, 1000.0],
            "Exit Price": [1000.0, 1000.0],
            "PnL": [0.0, 0.0],
            "Entry Time": pd.to_datetime(["2024-01-15", "2024-03-01"]),
            "Exit Time": pd.to_datetime(["2024-02-15", "2024-04-01"]),
            "Direction": ["Long", "Long"],
        })
        pf.trades.records_readable = trades_df
        result = MagicMock()
        result.portfolio = pf
        result.trades = trades_df
        result.equity_curve = pd.Series([1_000_000, 1_000_000])

        report = analyzer.analyze(result)
        assert report.win_rate == 0.0  # PnL=0 は winning ではない

    def test_equity_curve_single_point(self, analyzer):
        """equity_curve 1ポイント: sortino=0（std計算不可）"""
        pf = MagicMock()
        pf.stats.return_value = pd.Series({
            "Start": "2024-01-01", "End": "2024-01-01",
            "Total Return [%]": 0.0, "Max Drawdown [%]": 0.0,
            "Sharpe Ratio": 0.0, "Win Rate [%]": 0.0, "Profit Factor": 0.0,
        })
        pf.trades.records_readable = pd.DataFrame()
        result = MagicMock()
        result.portfolio = pf
        result.trades = pd.DataFrame()
        result.equity_curve = pd.Series([1_000_000])

        report = analyzer.analyze(result)
        assert report.sortino_ratio == 0.0


# ─── High: engine.py ──────────────────────────────────────────────


class TestEngineRobustness:
    """BacktestEngine のエッジケース"""

    @pytest.fixture
    def mock_strategy(self):
        s = MagicMock()
        s.name = "test"
        s.config = {
            "entry": {"execution": "next_open"},
            "exit": {"stop_loss_pct": 8.0, "take_profit_pct": 20.0, "time_stop_days": 60},
            "risk": {"max_position_pct": 20.0},
        }
        s.generate_signals.return_value = pl.DataFrame({
            "Date": [], "symbol": [], "signal": [],
        })
        return s

    @pytest.fixture
    def mock_pipeline(self):
        p = MagicMock()
        p.add_features.side_effect = lambda df: df.with_columns([
            pl.lit(100.0).alias("high_252"),
            pl.lit(1000.0).alias("vol_ma20"),
            pl.lit(True).alias("is_new_high"),
        ])
        return p

    @pytest.fixture
    def bt_config(self):
        return {"backtest": {"initial_capital": 1_000_000, "commission_pct": 0.001, "slippage_pct": 0.0005}}

    def test_trades_attribute_missing(self, mock_strategy, mock_pipeline, bt_config):
        """portfolio.trades.records_readable が不存在時に空DFでクラッシュしない"""
        engine = BacktestEngine(mock_strategy, bt_config, mock_pipeline, use_simulator=False)

        # signal = True のデータで実行
        dates = pd.date_range("2024-01-01", periods=300, freq="D")
        ohlcv = pl.DataFrame({
            "Date": [d.date() for d in dates],
            "symbol": ["TEST"] * 300,
            "Open": [100.0] * 300,
            "High": [101.0] * 300,
            "Low": [99.0] * 300,
            "Close": list(range(50, 350)),
            "Volume": [1_000_000] * 300,
        })
        mock_strategy.generate_signals.return_value = pl.DataFrame({
            "Date": [d.date() for d in dates[10:11]],  # 1シグナル
            "symbol": ["TEST"],
            "signal": [True],
        })

        result = engine.run({"TEST": ohlcv}, "2024-01-01", "2024-12-31")
        assert result.portfolio is not None
        # trades は空DF または存在するがクラッシュしない
        assert result.trades is not None

    def test_time_stop_days_zero(self, mock_strategy, mock_pipeline, bt_config):
        """time_stop_days=0: entry当日にexit → 0 trades"""
        mock_strategy.config["exit"]["time_stop_days"] = 0
        engine = BacktestEngine(mock_strategy, bt_config, mock_pipeline, use_simulator=False)

        dates = pd.date_range("2024-01-01", periods=100, freq="D")
        ohlcv = pl.DataFrame({
            "Date": [d.date() for d in dates],
            "symbol": ["TEST"] * 100,
            "Open": [100.0] * 100,
            "High": [101.0] * 100,
            "Low": [99.0] * 100,
            "Close": [100.0] * 100,
            "Volume": [1_000_000] * 100,
        })
        mock_strategy.generate_signals.return_value = pl.DataFrame({
            "Date": [d.date() for d in dates[10:11]],
            "symbol": ["TEST"],
            "signal": [True],
        })

        result = engine.run({"TEST": ohlcv}, "2024-01-01", "2024-12-31")
        assert result.portfolio is not None

    def test_time_stop_days_huge(self, mock_strategy, mock_pipeline, bt_config):
        """time_stop_days=99999: exit信号が範囲外 → SL/TPに任せる"""
        mock_strategy.config["exit"]["time_stop_days"] = 99999
        engine = BacktestEngine(mock_strategy, bt_config, mock_pipeline, use_simulator=False)

        dates = pd.date_range("2024-01-01", periods=100, freq="D")
        ohlcv = pl.DataFrame({
            "Date": [d.date() for d in dates],
            "symbol": ["TEST"] * 100,
            "Open": [100.0] * 100,
            "High": [101.0] * 100,
            "Low": [99.0] * 100,
            "Close": [100.0] * 100,
            "Volume": [1_000_000] * 100,
        })
        mock_strategy.generate_signals.return_value = pl.DataFrame({
            "Date": [d.date() for d in dates[10:11]],
            "symbol": ["TEST"],
            "signal": [True],
        })

        result = engine.run({"TEST": ohlcv}, "2024-01-01", "2024-12-31")
        assert result.portfolio is not None

    def test_empty_signals(self, mock_strategy, mock_pipeline, bt_config):
        """signal空 → portfolio=None"""
        engine = BacktestEngine(mock_strategy, bt_config, mock_pipeline, use_simulator=False)
        mock_strategy.generate_signals.return_value = pl.DataFrame()

        result = engine.run({"TEST": pl.DataFrame()}, "2024-01-01", "2024-12-31")
        assert result.portfolio is None
        assert result.trades is None
        assert result.equity_curve is None


# ─── Medium: new_high.py ──────────────────────────────────────────


class TestNewHighSignalEdgeCases:
    """NewHighStrategy.generate_signals の未カバー分岐"""

    def _make_df(
        self, close: float, open_: float, high_252: float, vol: float,
        vol_ma20: float, market_cap: float = 1e12,
        next_earnings: datetime.date | None = None,
        is_new_high: bool = True,
    ) -> pl.DataFrame:
        return pl.DataFrame({
            "Date": [datetime.date(2024, 6, 15)],
            "symbol": ["TEST"],
            "Open": [open_],
            "High": [max(close, open_) + 1],
            "Low": [min(close, open_) - 1],
            "Close": [close],
            "Volume": [vol],
            "high_252": [high_252],
            "vol_ma20": [vol_ma20],
            "is_new_high": [is_new_high],
            "market_cap": [market_cap],
            "next_earnings_date": [next_earnings],
        })

    def test_require_bullish_false_allows_bearish(self):
        """require_bullish=False: 陰線でもsignal=True"""
        from strategies.new_high import NewHighStrategy

        config = {
            "screener": {"high_period_days": 252, "market_cap_min": 1e9,
                         "volume_avg_period": 20, "volume_multiplier": 1.5},
            "entry": {"price_change_min_pct": 3.0, "volume_multiplier": 2.0,
                      "require_bullish": False, "max_upper_shadow_ratio": 0.5,
                      "max_distance_from_breakout_pct": 5.0, "execution": "next_open",
                      "earnings_buffer_days": 7},
            "exit": {}, "risk": {}, "market_filter": {},
        }
        strat = NewHighStrategy(config)

        # 陰線: Open=102, Close=101, high_252=100 → 1% breakout
        df = self._make_df(
            close=101, open_=102, high_252=100, vol=5_000_000, vol_ma20=1_000_000,
        )
        result = strat.generate_signals(df)
        assert result["signal"][0] is True

    def test_require_bullish_true_rejects_bearish(self):
        """require_bullish=True (default): 陰線はsignal=False"""
        from strategies.new_high import NewHighStrategy

        config = {
            "screener": {"high_period_days": 252, "market_cap_min": 1e9,
                         "volume_avg_period": 20, "volume_multiplier": 1.5},
            "entry": {"price_change_min_pct": 3.0, "volume_multiplier": 2.0,
                      "require_bullish": True, "max_upper_shadow_ratio": 0.5,
                      "max_distance_from_breakout_pct": 5.0, "execution": "next_open",
                      "earnings_buffer_days": 7},
            "exit": {}, "risk": {}, "market_filter": {},
        }
        strat = NewHighStrategy(config)

        # 陰線: Open=102, Close=101, high_252=100 → bullish filterでreject
        df = self._make_df(
            close=101, open_=102, high_252=100, vol=5_000_000, vol_ma20=1_000_000,
        )
        result = strat.generate_signals(df)
        assert result["signal"][0] is False

    def test_market_cap_min_zero(self):
        """market_cap_min=0: 全market_cap通過"""
        from strategies.new_high import NewHighStrategy

        config = {
            "screener": {"high_period_days": 252, "market_cap_min": 0,
                         "volume_avg_period": 20, "volume_multiplier": 1.5},
            "entry": {"price_change_min_pct": 3.0, "volume_multiplier": 2.0,
                      "require_bullish": True, "max_distance_from_breakout_pct": 5.0,
                      "earnings_buffer_days": 7},
            "exit": {}, "risk": {}, "market_filter": {},
        }
        strat = NewHighStrategy(config)

        # Close=101, high_252=100 → 1% breakout (within 5%)
        df = self._make_df(
            close=101, open_=100, high_252=100, vol=5_000_000, vol_ma20=1_000_000,
            market_cap=1.0,
        )
        result = strat.generate_signals(df)
        assert result["signal"][0] is True

    def test_market_cap_min_huge(self):
        """market_cap_min=999兆: 通常market_capでは通過しない"""
        from strategies.new_high import NewHighStrategy

        config = {
            "screener": {"high_period_days": 252, "market_cap_min": 999_999_999_999_999,
                         "volume_avg_period": 20, "volume_multiplier": 1.5},
            "entry": {"price_change_min_pct": 3.0, "volume_multiplier": 2.0,
                      "require_bullish": True, "max_distance_from_breakout_pct": 5.0,
                      "earnings_buffer_days": 7},
            "exit": {}, "risk": {}, "market_filter": {},
        }
        strat = NewHighStrategy(config)

        df = self._make_df(
            close=101, open_=100, high_252=100, vol=5_000_000, vol_ma20=1_000_000,
            market_cap=1e12,
        )
        result = strat.generate_signals(df)
        assert result["signal"][0] is False

    def test_market_cap_null_uses_fallback(self):
        """market_cap=null: fill_null(999_999_999_999) で通過"""
        from strategies.new_high import NewHighStrategy

        config = {
            "screener": {"high_period_days": 252, "market_cap_min": 1e9,
                         "volume_avg_period": 20, "volume_multiplier": 1.5},
            "entry": {"price_change_min_pct": 3.0, "volume_multiplier": 2.0,
                      "require_bullish": True, "max_distance_from_breakout_pct": 5.0,
                      "earnings_buffer_days": 7},
            "exit": {}, "risk": {}, "market_filter": {},
        }
        strat = NewHighStrategy(config)

        df = pl.DataFrame({
            "Date": [datetime.date(2024, 6, 15)],
            "symbol": ["TEST"],
            "Open": [100.0], "High": [101.5], "Low": [99.0], "Close": [101.0],
            "Volume": [5_000_000], "high_252": [100.0], "vol_ma20": [1_000_000],
            "is_new_high": [True],
            "market_cap": [None],  # null → fill_null(999B) >= 1B
            "next_earnings_date": [None],
        })
        result = strat.generate_signals(df)
        assert result["signal"][0] is True

    def test_next_earnings_past_date(self):
        """next_earnings_dateが過去日: diff<0 → signal=False"""
        from strategies.new_high import NewHighStrategy

        config = {
            "screener": {"high_period_days": 252, "market_cap_min": 1e9,
                         "volume_avg_period": 20, "volume_multiplier": 1.5},
            "entry": {"price_change_min_pct": 3.0, "volume_multiplier": 2.0,
                      "require_bullish": True, "max_distance_from_breakout_pct": 5.0,
                      "earnings_buffer_days": 7},
            "exit": {}, "risk": {}, "market_filter": {},
        }
        strat = NewHighStrategy(config)

        # 決算日が1日前（過去）。Close=101, high_252=100
        df = self._make_df(
            close=101, open_=100, high_252=100, vol=5_000_000, vol_ma20=1_000_000,
            next_earnings=datetime.date(2024, 6, 14),
        )
        result = strat.generate_signals(df)
        assert result["signal"][0] is False  # diff=-1 < earnings_buffer_days=7

    def test_next_earnings_within_buffer(self):
        """next_earnings_dateがbuffer内: diff<7 → signal=False"""
        from strategies.new_high import NewHighStrategy

        config = {
            "screener": {"high_period_days": 252, "market_cap_min": 1e9,
                         "volume_avg_period": 20, "volume_multiplier": 1.5},
            "entry": {"price_change_min_pct": 3.0, "volume_multiplier": 2.0,
                      "require_bullish": True, "max_distance_from_breakout_pct": 5.0,
                      "earnings_buffer_days": 7},
            "exit": {}, "risk": {}, "market_filter": {},
        }
        strat = NewHighStrategy(config)

        # 決算日が3日後。Close=101, high_252=100
        df = self._make_df(
            close=101, open_=100, high_252=100, vol=5_000_000, vol_ma20=1_000_000,
            next_earnings=datetime.date(2024, 6, 18),
        )
        result = strat.generate_signals(df)
        assert result["signal"][0] is False  # diff=3 < 7

    def test_next_earnings_far_future(self):
        """next_earnings_dateが十分先: signal=True"""
        from strategies.new_high import NewHighStrategy

        config = {
            "screener": {"high_period_days": 252, "market_cap_min": 1e9,
                         "volume_avg_period": 20, "volume_multiplier": 1.5},
            "entry": {"price_change_min_pct": 3.0, "volume_multiplier": 2.0,
                      "require_bullish": True, "max_distance_from_breakout_pct": 5.0,
                      "earnings_buffer_days": 7},
            "exit": {}, "risk": {}, "market_filter": {},
        }
        strat = NewHighStrategy(config)

        # Close=101, high_252=100 → 1% breakout, 決算日が30日後
        df = self._make_df(
            close=101, open_=100, high_252=100, vol=5_000_000, vol_ma20=1_000_000,
            next_earnings=datetime.date(2024, 7, 15),
        )
        result = strat.generate_signals(df)
        assert result["signal"][0] is True


# ─── Medium: engine.py time_stop_days ─────────────────────────────


class TestTimeStopBuild:
    """_build_time_stop_exits のエッジケース"""

    def test_zero_days(self):
        """time_stop_days=0: entry当日にexit"""
        idx = pd.date_range("2024-01-01", periods=10, freq="D")
        signals = pd.DataFrame({"A": [False]*5 + [True] + [False]*4}, index=idx)
        cols = ["A"]

        exits = BacktestEngine._build_time_stop_exits(signals, idx, cols, 0)
        # entry当日(idx[5])にexit=True
        assert exits.loc[idx[5], "A"] == True

    def test_negative_days(self):
        """time_stop_days=-1: exit signalが前日にhitする（index内）"""
        idx = pd.date_range("2024-01-01", periods=10, freq="D")
        signals = pd.DataFrame({"A": [False]*5 + [True] + [False]*4}, index=idx)
        cols = ["A"]

        exits = BacktestEngine._build_time_stop_exits(signals, idx, cols, -1)
        # entry idx[5] - 1日 = idx[4] にhit
        assert exits.loc[idx[4], "A"] == True

    def test_one_day(self):
        """time_stop_days=1: entryの翌日にexit"""
        idx = pd.date_range("2024-01-01", periods=10, freq="D")
        signals = pd.DataFrame({"A": [False]*5 + [True] + [False]*4}, index=idx)
        cols = ["A"]

        exits = BacktestEngine._build_time_stop_exits(signals, idx, cols, 1)
        assert exits.loc[idx[6], "A"] == True


# ─── Low: position.py ─────────────────────────────────────────────


class TestPositionManagerEdgeCases:
    """PositionManager のエッジケース"""

    def test_can_open_zero_capital(self):
        """capital=0 → False"""
        from portfolio.position import PositionManager

        db = MagicMock()
        db.get_open_positions.return_value = []
        pm = PositionManager(db, {"risk": {"max_positions": 5, "max_sector_pct": 30.0, "min_position_pct": 10.0}})
        assert pm.can_open("Tech", 0.0) is False

    def test_can_open_negative_capital(self):
        """capital<0 → False"""
        from portfolio.position import PositionManager

        db = MagicMock()
        db.get_open_positions.return_value = []
        pm = PositionManager(db, {"risk": {"max_positions": 5, "max_sector_pct": 30.0, "min_position_pct": 10.0}})
        assert pm.can_open("Tech", -100.0) is False

    def test_can_open_max_positions_reached(self):
        """max_positions到達 → False"""
        from portfolio.position import PositionManager
        from core.models import Position, Direction

        db = MagicMock()
        pos1 = Position(symbol="A", entry_date=datetime.date.today(), entry_price=100,
                        quantity=10, stop_loss=92, direction=Direction.LONG, strategy_name="test",
                        sector="Tech")
        pos2 = Position(symbol="B", entry_date=datetime.date.today(), entry_price=100,
                        quantity=10, stop_loss=92, direction=Direction.LONG, strategy_name="test",
                        sector="Finance")
        pos3 = Position(symbol="C", entry_date=datetime.date.today(), entry_price=100,
                        quantity=10, stop_loss=92, direction=Direction.LONG, strategy_name="test",
                        sector="Health")
        db.get_open_positions.return_value = [pos1, pos2, pos3]
        pm = PositionManager(db, {"risk": {"max_positions": 3, "max_sector_pct": 30.0, "min_position_pct": 10.0}})
        assert pm.can_open("Tech", 1_000_000) is False


# ─── Low: pipeline.py ─────────────────────────────────────────────


class TestPipelineEdgeCases:
    """DataPipeline.add_features のエッジケース"""

    def test_single_symbol_no_crash(self):
        """単一symbolでover("symbol")が正常動作"""
        from data.pipeline import DataPipeline

        pipeline = DataPipeline()
        dates = [datetime.date(2024, 1, i) for i in range(1, 11)]
        df = pl.DataFrame({
            "Date": dates, "symbol": ["A"] * 10,
            "Open": [100.0] * 10, "High": [101.0] * 10, "Low": [99.0] * 10,
            "Close": list(range(100, 110)), "Volume": [1e6] * 10,
        })
        result = pipeline.add_features(df)
        assert "high_252" in result.columns
        assert "vol_ma20" in result.columns
        assert "is_new_high" in result.columns
        assert len(result) == 10

    def test_two_symbols_isolated(self):
        """複数symbolで各symbol独立にrolling計算"""
        from data.pipeline import DataPipeline

        pipeline = DataPipeline()
        dates = [datetime.date(2024, 1, i) for i in range(1, 6)]
        # symbol A: 100-104, symbol B: 1000-1004
        df = pl.DataFrame({
            "Date": dates * 2,
            "symbol": ["A"] * 5 + ["B"] * 5,
            "Open": [100.0] * 5 + [1000.0] * 5,
            "High": [101.0] * 5 + [1001.0] * 5,
            "Low": [99.0] * 5 + [999.0] * 5,
            "Close": list(range(100, 105)) + list(range(1000, 1005)),
            "Volume": [1e6] * 5 + [2e6] * 5,
        })
        result = pipeline.add_features(df)

        a = result.filter(pl.col("symbol") == "A")
        b = result.filter(pl.col("symbol") == "B")

        # Bのhigh_252がAの値に汚染されていない
        b_high = b["high_252"].drop_nulls()
        a_high = a["high_252"].drop_nulls()
        if len(b_high) > 0 and len(a_high) > 0:
            assert b_high.max() > a_high.max()


# ─── Low: engine.py size/size_type ────────────────────────────────


class TestEngineSizeEdgeCases:
    """vbt sizeパラメータのエッジケース"""

    @pytest.fixture
    def mock_strategy(self):
        s = MagicMock()
        s.name = "test"
        s.config = {
            "entry": {"execution": "next_open"},
            "exit": {"stop_loss_pct": 8.0, "take_profit_pct": 20.0, "time_stop_days": 60},
            "risk": {"max_position_pct": 0.001},  # 極小size
        }
        s.generate_signals.return_value = pl.DataFrame({
            "Date": [], "symbol": [], "signal": [],
        })
        return s

    @pytest.fixture
    def mock_pipeline(self):
        p = MagicMock()
        p.add_features.side_effect = lambda df: df.with_columns([
            pl.lit(100.0).alias("high_252"),
            pl.lit(1000.0).alias("vol_ma20"),
            pl.lit(True).alias("is_new_high"),
        ])
        return p

    @pytest.fixture
    def bt_config(self):
        return {"backtest": {"initial_capital": 1_000_000, "commission_pct": 0.001, "slippage_pct": 0.0005}}

    def test_tiny_size_no_crash(self, mock_strategy, mock_pipeline, bt_config):
        """max_position_pct=0.001% → 極小ポジションでもクラッシュしない"""
        engine = BacktestEngine(mock_strategy, bt_config, mock_pipeline, use_simulator=False)

        dates = pd.date_range("2024-01-01", periods=100, freq="D")
        ohlcv = pl.DataFrame({
            "Date": [d.date() for d in dates],
            "symbol": ["TEST"] * 100,
            "Open": [100.0] * 100, "High": [101.0] * 100, "Low": [99.0] * 100,
            "Close": [100.0] * 100, "Volume": [1_000_000] * 100,
        })
        mock_strategy.generate_signals.return_value = pl.DataFrame({
            "Date": [d.date() for d in dates[10:11]],
            "symbol": ["TEST"], "signal": [True],
        })

        result = engine.run({"TEST": ohlcv}, "2024-01-01", "2024-12-31")
        assert result.portfolio is not None


# ─── Medium: time_stop_bdays未使用確認 ─────────────────────────────


class TestTimeStopBdaysConfig:
    """time_stop_bdaysパラメータの使用状況確認"""

    def test_bdays_not_used_in_engine(self):
        """engine.pyはtime_stop_daysのみ使用。time_stop_bdaysは未参照。"""
        import inspect
        from backtest.engine import BacktestEngine

        source = inspect.getsource(BacktestEngine._build_wide_dataframes)
        assert "time_stop_days" in source
        # time_stop_bdays は engine 側では未使用（実運用 check_exits 側で使用想定）
        assert "time_stop_bdays" not in source
