"""Phase 2: data/store.py — DataStore テスト"""
from __future__ import annotations

import datetime

import polars as pl
import pytest

from data.store import DataStore


@pytest.fixture
def store(tmp_path: str) -> DataStore:
    return DataStore(store_dir=str(tmp_path))


SAMPLE_DF = pl.DataFrame(
    {
        "Date": [datetime.date(2024, 1, 15), datetime.date(2024, 1, 16)],
        "symbol": ["7203.T", "7203.T"],
        "Open": [1000.0, 1010.0],
        "High": [1020.0, 1030.0],
        "Low": [990.0, 1000.0],
        "Close": [1010.0, 1020.0],
        "Volume": [1_000_000, 1_200_000],
    }
)

SAMPLE_VI = pl.DataFrame(
    {
        "Date": [datetime.date(2024, 1, 15), datetime.date(2024, 1, 16)],
        "Close": [20.0, 21.0],
    }
)


class TestInit:
    def test_creates_dir(self, tmp_path: str) -> None:
        d = str(tmp_path) + "/custom"
        DataStore(store_dir=d)
        assert __import__("pathlib").Path(d).exists()


class TestSave:
    def test_save_new(self, store: DataStore) -> None:
        store.save("yahoo", SAMPLE_DF)
        df = store._read("yahoo")
        assert df.shape[0] == 2

    def test_save_upsert(self, store: DataStore) -> None:
        store.save("yahoo", SAMPLE_DF)
        df2 = pl.DataFrame(
            {
                "Date": [datetime.date(2024, 1, 16), datetime.date(2024, 1, 17)],
                "symbol": ["7203.T", "7203.T"],
                "Open": [1010.0, 1020.0],
                "High": [1030.0, 1040.0],
                "Low": [1000.0, 1010.0],
                "Close": [1020.0, 1030.0],
                "Volume": [1_200_000, 1_100_000],
            }
        )
        store.save("yahoo", df2)
        df = store._read("yahoo")
        assert df.shape[0] == 3  # 重複除去

    def test_save_no_symbol(self, store: DataStore) -> None:
        store.save("vi", SAMPLE_VI)
        df = store._read("vi")
        assert df.shape[0] == 2

    def test_save_upsert_no_symbol(self, store: DataStore) -> None:
        store.save("vi", SAMPLE_VI)
        store.save("vi", SAMPLE_VI)  # 同じデータ
        df = store._read("vi")
        assert df.shape[0] == 2  # 重複除去


class TestGetOHLCV:
    def test_found(self, store: DataStore) -> None:
        store.save("yahoo", SAMPLE_DF)
        df = store.get_ohlcv("yahoo", "7203.T", "2024-01-15", "2024-01-16")
        assert df is not None
        assert df.shape[0] == 2

    def test_not_found(self, store: DataStore) -> None:
        df = store.get_ohlcv("yahoo", "7203.T", "2024-01-15", "2024-01-16")
        assert df is None

    def test_partial(self, store: DataStore) -> None:
        store.save("yahoo", SAMPLE_DF)
        df = store.get_ohlcv("yahoo", "7203.T", "2024-01-15", "2024-01-17")
        assert df is not None  # 1/17がなくても部分データを返す


class TestHasData:
    def test_true(self, store: DataStore) -> None:
        store.save("yahoo", SAMPLE_DF)
        assert store.has_data("yahoo", "7203.T", "2024-01-15", "2024-01-16") is True

    def test_partial_true(self, store: DataStore) -> None:
        store.save("yahoo", SAMPLE_DF)
        # 一部でもデータがあれば True
        assert store.has_data("yahoo", "7203.T", "2024-01-15", "2024-01-17") is True

    def test_wrong_symbol(self, store: DataStore) -> None:
        store.save("yahoo", SAMPLE_DF)
        assert store.has_data("yahoo", "6758.T", "2024-01-15", "2024-01-16") is False


class TestMissingSymbols:
    def test_all_present(self, store: DataStore) -> None:
        store.save("yahoo", SAMPLE_DF)
        missing = store.missing_symbols("yahoo", ["7203.T"], "2024-01-15", "2024-01-16")
        assert missing == []

    def test_all_missing(self, store: DataStore) -> None:
        missing = store.missing_symbols("yahoo", ["7203.T"], "2024-01-15", "2024-01-16")
        assert missing == ["7203.T"]

    def test_partial(self, store: DataStore) -> None:
        df2 = SAMPLE_DF.with_columns(pl.lit("6758.T").alias("symbol"))
        store.save("yahoo", pl.concat([SAMPLE_DF, df2]))
        missing = store.missing_symbols("yahoo", ["7203.T", "9999.T"], "2024-01-15", "2024-01-16")
        assert missing == ["9999.T"]


class TestGetOHLCVBatch:
    def test_basic(self, store: DataStore) -> None:
        df2 = SAMPLE_DF.with_columns(pl.lit("6758.T").alias("symbol"))
        store.save("yahoo", pl.concat([SAMPLE_DF, df2]))
        result = store.get_ohlcv_batch("yahoo", ["7203.T", "6758.T"], "2024-01-15", "2024-01-16")
        assert result.shape[0] == 4

    def test_empty(self, store: DataStore) -> None:
        result = store.get_ohlcv_batch("yahoo", ["7203.T"], "2024-01-15", "2024-01-16")
        assert result.is_empty()


class TestMixedNumericTypes:
    def test_int_parquet_and_float_upsert(self, store: DataStore) -> None:
        """既存Int64(Volume) + 新規Float64 をconcatしても壊れない"""
        import datetime as dt

        old = pl.DataFrame({
            "Date": [dt.date(2024, 1, 15)],
            "symbol": ["7203.T"],
            "Open": [1000.0], "High": [1010.0], "Low": [990.0], "Close": [1005.0],
            "Volume": [1_000_000],  # Int64
        })
        store.save("yahoo", old)
        new = old.with_columns(
            pl.lit(dt.date(2024, 1, 16)).alias("Date"),
            pl.col("Volume").cast(pl.Float64),
        )
        store.save("yahoo", new)
        out = store.get_ohlcv("yahoo", "7203.T", "2024-01-15", "2024-01-16")
        assert out is not None and out.shape[0] == 2
        assert out.schema["Volume"] == pl.Float64


class TestFundamentals:
    def test_save_and_get(self, store: DataStore) -> None:
        df = pl.DataFrame({
            "symbol": ["7203.T"],
            "sector": ["電気機器"],
            "market_cap": [5_000_000_000_000.0],
        })
        store.save_fundamentals(df)
        result = store.get_fundamentals("7203.T")
        assert result is not None
        assert result["symbol"] == "7203.T"
        assert result["sector"] == "電気機器"

    def test_get_missing(self, store: DataStore) -> None:
        result = store.get_fundamentals("7203.T")
        assert result is None

    def test_upsert(self, store: DataStore) -> None:
        df1 = pl.DataFrame({
            "symbol": ["7203.T"],
            "sector": ["電気機器"],
            "market_cap": [5_000_000_000_000.0],
        })
        store.save_fundamentals(df1)
        df2 = pl.DataFrame({
            "symbol": ["7203.T"],
            "sector": ["輸送用機器"],
            "market_cap": [6_000_000_000_000.0],
        })
        store.save_fundamentals(df2)
        result = store.get_fundamentals("7203.T")
        assert result is not None
        assert result["sector"] == "輸送用機器"  # 上書き
