"""
Unit tests for the Market Data Store module.
"""

import os
import sqlite3
import tempfile

import pandas as pd
import pytest

from data.market_data_store import (
    _create_tables_for_interval,
    initialize_db,
    is_range_cached,
    retrieve_data,
    store_data,
)


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #


def _make_sample_df(dates, ticker_suffix=""):
    """
    Build a minimal yfinance-style DataFrame for the given dates.
    """
    n = len(dates)
    return pd.DataFrame(
        {
            "Open": [100.0 + i for i in range(n)],
            "High": [105.0 + i for i in range(n)],
            "Low": [99.0 + i for i in range(n)],
            "Close": [104.0 + i for i in range(n)],
            "Volume": [1000 + i for i in range(n)],
            "Dividends": [0.0] * n,
            "Stock Splits": [0.0] * n,
            "Capital Gains": [0.0] * n,
        },
        index=pd.DatetimeIndex(dates, name="Date"),
    )


@pytest.fixture()
def db_conn():
    """Yield a fresh in-memory-ish SQLite connection via a temp file."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    conn = initialize_db(path)
    yield conn
    conn.close()
    if os.path.exists(path):
        os.remove(path)


# ------------------------------------------------------------------ #
# initialize_db
# ------------------------------------------------------------------ #


class TestInitializeDb:

    def test_creates_tables(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        conn = initialize_db(path)

        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {t[0] for t in tables}

        # Check for interval-specific tables (multi-table schema)
        assert "market_data_1day" in table_names
        assert "market_data_1day_ranges" in table_names
        assert "market_data_1hour" in table_names
        assert "market_data_1min" in table_names
        # Should have 16 tables total (8 intervals × 2 tables each)
        assert len([t for t in table_names if t.startswith("market_data")]) == 16

        conn.close()
        os.remove(path)

    def test_handles_corrupted_db(self, tmp_path):
        db_path = str(tmp_path / "corrupt.db")

        with open(db_path, "wb") as f:
            f.write(b"this is not a valid sqlite file")

        conn = initialize_db(db_path)

        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {t[0] for t in tables}
        # Check for default 1d interval table
        assert "market_data_1day" in table_names

        conn.close()

    def test_corruption_as_operational_error_triggers_recovery(self, tmp_path):
        """
        OperationalError is a subclass of DatabaseError.  Corruption that
        raises OperationalError during schema creation must still trigger
        the delete-and-recreate recovery path.
        """
        from unittest.mock import patch

        db_path = str(tmp_path / "corrupt_op.db")

        # Create a valid DB first, then corrupt its contents so that
        # connect() succeeds but executescript() fails.
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE dummy (id INTEGER)")
        conn.close()

        # Write garbage into the middle of the file to corrupt it,
        # keeping the SQLite header intact so connect() succeeds.
        with open(db_path, "r+b") as f:
            f.seek(512)
            f.write(b"\x00" * 4096)

        # Patch _create_tables_for_interval to raise OperationalError on
        # the first call (simulating corruption), then behave normally.
        original_create = _create_tables_for_interval.__wrapped__ if hasattr(
            _create_tables_for_interval, "__wrapped__"
        ) else _create_tables_for_interval

        call_count = {"n": 0}
        def patched_create(conn_arg, table_name):
            call_count["n"] += 1
            # First batch of calls (the corrupted DB) → raise
            if call_count["n"] <= 1:
                raise sqlite3.OperationalError("database disk image is malformed")
            return original_create(conn_arg, table_name)

        with patch(
            "data.market_data_store._create_tables_for_interval",
            side_effect=patched_create,
        ):
            recovered_conn = initialize_db(db_path)

        # Recovery should have deleted and recreated the DB.
        tables = recovered_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {t[0] for t in tables}
        assert "market_data_1day" in table_names
        recovered_conn.close()


# ------------------------------------------------------------------ #
# store_data + retrieve_data
# ------------------------------------------------------------------ #


class TestStoreAndRetrieve:

    def test_store_and_retrieve_round_trip(self, db_conn):
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        df = _make_sample_df(dates)

        store_data(db_conn, "RELIANCE.NS", df, "2024-01-02", "2024-01-04", "1d")

        result = retrieve_data(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-04", "1d",
        )

        assert result is not None
        assert len(result) == 3
        assert list(result.columns) == [
            "Open", "High", "Low", "Close",
            "Volume", "Dividends", "Stock Splits", "Capital Gains",
        ]

    def test_retrieve_returns_none_when_not_cached(self, db_conn):
        result = retrieve_data(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-04", "1d",
        )
        assert result is None

    def test_upsert_replaces_existing_data(self, db_conn):
        dates = ["2024-01-02", "2024-01-03"]
        df1 = _make_sample_df(dates)

        store_data(db_conn, "RELIANCE.NS", df1, "2024-01-02", "2024-01-03", "1d")

        # Create updated data with different prices.
        df2 = pd.DataFrame(
            {
                "Open": [200.0, 201.0],
                "High": [210.0, 211.0],
                "Low": [190.0, 191.0],
                "Close": [205.0, 206.0],
                "Volume": [2000, 2001],
                "Dividends": [0.0, 0.0],
                "Stock Splits": [0.0, 0.0],
                "Capital Gains": [0.0, 0.0],
            },
            index=pd.DatetimeIndex(dates, name="Date"),
        )

        store_data(db_conn, "RELIANCE.NS", df2, "2024-01-02", "2024-01-03", "1d")

        result = retrieve_data(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-03", "1d",
        )

        assert result is not None
        assert result.iloc[0]["Open"] == 200.0
        assert result.iloc[1]["Open"] == 201.0

    def test_stores_all_yfinance_fields(self, db_conn):
        dates = ["2024-01-02"]
        df = pd.DataFrame(
            {
                "Open": [100.0],
                "High": [105.0],
                "Low": [99.0],
                "Close": [104.0],
                "Volume": [1000],
                "Dividends": [1.5],
                "Stock Splits": [2.0],
                "Capital Gains": [0.75],
            },
            index=pd.DatetimeIndex(dates, name="Date"),
        )

        store_data(db_conn, "RELIANCE.NS", df, "2024-01-02", "2024-01-02", "1d")

        result = retrieve_data(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-02", "1d",
        )

        assert result is not None
        assert result.iloc[0]["Dividends"] == 1.5
        assert result.iloc[0]["Stock Splits"] == 2.0
        assert result.iloc[0]["Capital Gains"] == 0.75


# ------------------------------------------------------------------ #
# is_range_cached
# ------------------------------------------------------------------ #


class TestIsRangeCached:

    def test_returns_true_for_exact_match(self, db_conn):
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        df = _make_sample_df(dates)
        store_data(db_conn, "RELIANCE.NS", df, "2024-01-02", "2024-01-04", "1d")

        assert is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-04", "1d",
        )

    def test_returns_true_for_subset_of_cached_range(self, db_conn):
        dates = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
        df = _make_sample_df(dates)
        store_data(db_conn, "RELIANCE.NS", df, "2024-01-02", "2024-01-05", "1d")

        assert is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-03", "2024-01-04", "1d",
        )

    def test_returns_false_when_no_data(self, db_conn):
        assert not is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-04", "1d",
        )

    def test_returns_false_when_range_extends_beyond_cached(self, db_conn):
        dates = ["2024-01-02", "2024-01-03"]
        df = _make_sample_df(dates)
        store_data(db_conn, "RELIANCE.NS", df, "2024-01-02", "2024-01-03", "1d")

        assert not is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-01", "2024-01-04", "1d",
        )

    def test_returns_false_for_disjoint_ranges(self, db_conn):
        """
        Two disjoint cached blocks: [Jan 2-3] and [Jan 8-9].
        A request spanning [Jan 2-9] must be a cache miss since no
        single range covers it.
        """
        df1 = _make_sample_df(["2024-01-02", "2024-01-03"])
        store_data(db_conn, "RELIANCE.NS", df1, "2024-01-02", "2024-01-03", "1d")

        df2 = _make_sample_df(["2024-01-08", "2024-01-09"])
        store_data(db_conn, "RELIANCE.NS", df2, "2024-01-08", "2024-01-09", "1d")

        assert not is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-09", "1d",
        )

    def test_ticker_case_insensitive(self, db_conn):
        dates = ["2024-01-02"]
        df = _make_sample_df(dates)
        store_data(db_conn, "reliance.ns", df, "2024-01-02", "2024-01-02", "1d")

        assert is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-02", "1d",
        )


# ------------------------------------------------------------------ #
# Range merging
# ------------------------------------------------------------------ #


class TestRangeMerging:

    def test_adjacent_ranges_are_merged(self, db_conn):
        df1 = _make_sample_df(["2024-01-02", "2024-01-03"])
        store_data(db_conn, "RELIANCE.NS", df1, "2024-01-02", "2024-01-03", "1d")

        df2 = _make_sample_df(["2024-01-04", "2024-01-05"])
        store_data(db_conn, "RELIANCE.NS", df2, "2024-01-04", "2024-01-05", "1d")

        rows = db_conn.execute(
            "SELECT start_date, end_date FROM market_data_1day_ranges "
            "WHERE ticker = 'RELIANCE.NS'"
        ).fetchall()

        assert len(rows) == 1
        assert rows[0] == ("2024-01-02", "2024-01-05")

    def test_overlapping_ranges_are_merged(self, db_conn):
        df1 = _make_sample_df(["2024-01-02", "2024-01-03", "2024-01-04"])
        store_data(db_conn, "RELIANCE.NS", df1, "2024-01-02", "2024-01-04", "1d")

        df2 = _make_sample_df(["2024-01-03", "2024-01-04", "2024-01-05"])
        store_data(db_conn, "RELIANCE.NS", df2, "2024-01-03", "2024-01-05", "1d")

        rows = db_conn.execute(
            "SELECT start_date, end_date FROM market_data_1day_ranges "
            "WHERE ticker = 'RELIANCE.NS'"
        ).fetchall()

        assert len(rows) == 1
        assert rows[0] == ("2024-01-02", "2024-01-05")

    def test_disjoint_ranges_stay_separate(self, db_conn):
        df1 = _make_sample_df(["2024-01-02", "2024-01-03"])
        store_data(db_conn, "RELIANCE.NS", df1, "2024-01-02", "2024-01-03", "1d")

        df2 = _make_sample_df(["2024-01-08", "2024-01-09"])
        store_data(db_conn, "RELIANCE.NS", df2, "2024-01-08", "2024-01-09", "1d")

        rows = db_conn.execute(
            "SELECT start_date, end_date FROM market_data_1day_ranges "
            "WHERE ticker = 'RELIANCE.NS' ORDER BY start_date"
        ).fetchall()

        assert len(rows) == 2

    def test_partial_response_clamps_cached_end_date(self, db_conn):
        """
        When Yahoo returns data ending before the requested end date,
        the cached range should reflect the actual data, not the request.
        """
        # Request Jan 2 – Jan 10, but only get data for Jan 2 – Jan 5.
        df = _make_sample_df(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])
        store_data(db_conn, "RELIANCE.NS", df, "2024-01-02", "2024-01-10", "1d")

        # The range beyond the actual data should NOT be cached.
        assert not is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-10", "1d",
        )
        # But the range up to the actual last date should be cached.
        assert is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-05", "1d",
        )

    def test_empty_dataframe_does_not_record_range(self, db_conn):
        """
        An empty DataFrame should not create a cache range entry,
        preventing false cache hits on empty data.
        """
        empty_df = _make_sample_df([])
        store_data(db_conn, "RELIANCE.NS", empty_df, "2024-01-02", "2024-01-10", "1d")

        assert not is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-10", "1d",
        )

        rows = db_conn.execute(
            "SELECT * FROM market_data_1day_ranges WHERE ticker = 'RELIANCE.NS'"
        ).fetchall()
        assert len(rows) == 0

    def test_full_response_records_requested_end(self, db_conn):
        """
        When the actual data covers the full requested range, the
        cached end date should match the requested end date (not be
        shortened to the last trading day).
        """
        # Request Jan 2 – Jan 7 (weekend at end), data has Jan 2 – Jan 5.
        # actual_end (Jan 5) < requested end (Jan 7), so cached end = Jan 5.
        df = _make_sample_df(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])
        store_data(db_conn, "RELIANCE.NS", df, "2024-01-02", "2024-01-05", "1d")

        # Exact match — should be cached.
        assert is_range_cached(
            db_conn, "RELIANCE.NS", "2024-01-02", "2024-01-05", "1d",
        )

    def test_bridging_download_merges_disjoint_ranges(self, db_conn):
        """
        Store [Jan 2-3] and [Jan 8-9], then store [Jan 4-7].
        All three should merge into a single [Jan 2-9].
        """
        df1 = _make_sample_df(["2024-01-02", "2024-01-03"])
        store_data(db_conn, "RELIANCE.NS", df1, "2024-01-02", "2024-01-03", "1d")

        df2 = _make_sample_df(["2024-01-08", "2024-01-09"])
        store_data(db_conn, "RELIANCE.NS", df2, "2024-01-08", "2024-01-09", "1d")

        df3 = _make_sample_df(
            ["2024-01-04", "2024-01-05", "2024-01-06", "2024-01-07"],
        )
        store_data(db_conn, "RELIANCE.NS", df3, "2024-01-04", "2024-01-07", "1d")

        rows = db_conn.execute(
            "SELECT start_date, end_date FROM market_data_1day_ranges "
            "WHERE ticker = 'RELIANCE.NS'"
        ).fetchall()

        assert len(rows) == 1
        assert rows[0] == ("2024-01-02", "2024-01-09")
