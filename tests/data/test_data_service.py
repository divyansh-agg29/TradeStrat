"""
Unit tests for the Market Data service.
"""

import sqlite3
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from data.service import get_stock_data


class TestGetStockData:

    @patch("data.service.retrieve_market_data")
    @patch("data.service.initialize_db")
    @patch("data.service.validate_request")
    def test_success(
        self,
        mock_validate_request,
        mock_initialize_db,
        mock_retrieve,
    ):
        """
        Verify that the service validates the request, initialises the
        database, and delegates to retrieve_market_data.
        """
        import data.service as svc
        svc.close_db()

        cleaned_df = pd.DataFrame(
            {
                "Open": [100.0],
                "High": [105.0],
                "Low": [99.0],
                "Close": [104.0],
                "Volume": [1000],
            }
        )

        mock_conn = MagicMock()
        mock_initialize_db.return_value = mock_conn
        mock_retrieve.return_value = cleaned_df

        result = get_stock_data(
            "RELIANCE.NS",
            "2024-01-01",
            "2024-12-31",
            "test.db",
        )

        mock_validate_request.assert_called_once_with(
            ticker="RELIANCE.NS",
            start_date="2024-01-01",
            end_date="2024-12-31",
            interval="1d",
        )

        mock_initialize_db.assert_called_once()

        mock_retrieve.assert_called_once_with(
            ticker="RELIANCE.NS",
            start_date="2024-01-01",
            end_date="2024-12-31",
            conn=mock_conn,
            interval="1d",
        )

        pd.testing.assert_frame_equal(result, cleaned_df)

    @patch("data.service.retrieve_market_data")
    @patch("data.service.initialize_db")
    @patch("data.service.validate_request")
    def test_validation_failure(
        self,
        mock_validate_request,
        mock_initialize_db,
        mock_retrieve,
    ):
        """
        Verify that validation errors are propagated and no
        further processing occurs.
        """
        import data.service as svc
        svc.close_db()

        mock_validate_request.side_effect = ValueError("Invalid request.")

        with pytest.raises(ValueError, match="Invalid request."):
            get_stock_data(
                "INVALID",
                "2024-01-01",
                "2024-12-31",
                "test.db",
            )

        mock_initialize_db.assert_not_called()
        mock_retrieve.assert_not_called()

    @patch("data.service.retrieve_market_data")
    @patch("data.service.initialize_db")
    @patch("data.service.validate_request")
    def test_retrieval_failure(
        self,
        mock_validate_request,
        mock_initialize_db,
        mock_retrieve,
    ):
        """
        Verify that errors from retrieve_market_data are propagated.
        """
        import data.service as svc
        svc.close_db()

        mock_conn = MagicMock()
        mock_initialize_db.return_value = mock_conn
        mock_retrieve.side_effect = ConnectionError("Download failed.")

        with pytest.raises(
            ConnectionError,
            match="Download failed.",
        ):
            get_stock_data(
                "RELIANCE.NS",
                "2024-01-01",
                "2024-12-31",
                "test.db",
            )

        mock_validate_request.assert_called_once()
        mock_initialize_db.assert_called_once()
        mock_retrieve.assert_called_once()

    @patch("data.service.retrieve_market_data")
    @patch("data.service.initialize_db")
    @patch("data.service.validate_request")
    def test_cleaning_failure(
        self,
        mock_validate_request,
        mock_initialize_db,
        mock_retrieve,
    ):
        """
        Verify that cleaning errors (raised inside retrieve_market_data)
        are propagated.
        """
        import data.service as svc
        svc.close_db()

        mock_conn = MagicMock()
        mock_initialize_db.return_value = mock_conn
        mock_retrieve.side_effect = ValueError("Invalid market data.")

        with pytest.raises(
            ValueError,
            match="Invalid market data.",
        ):
            get_stock_data(
                "RELIANCE.NS",
                "2024-01-01",
                "2024-12-31",
                "test.db",
            )

        mock_validate_request.assert_called_once()
        mock_initialize_db.assert_called_once()
        mock_retrieve.assert_called_once()

    @patch("data.service.retrieve_market_data")
    @patch("data.service.initialize_db")
    @patch("data.service.validate_request")
    def test_db_connection_reused_across_calls(
        self,
        mock_validate_request,
        mock_initialize_db,
        mock_retrieve,
    ):
        """
        Verify that initialize_db is called only once even when
        get_stock_data is called multiple times.
        """
        import data.service as svc
        svc.close_db()

        mock_conn = MagicMock()
        mock_initialize_db.return_value = mock_conn
        mock_retrieve.return_value = pd.DataFrame()

        get_stock_data("RELIANCE.NS", "2024-01-01", "2024-06-30", "test.db")
        get_stock_data("TCS.NS", "2024-01-01", "2024-06-30", "test.db")

        mock_initialize_db.assert_called_once()
        assert mock_retrieve.call_count == 2


class TestGetConnectionStaleHandling:

    @patch("data.service.initialize_db")
    def test_stale_connection_is_closed_before_reconnect(
        self,
        mock_initialize_db,
    ):
        """Verify that a stale connection is closed, not leaked."""
        import data.service as svc

        svc.close_db()

        stale_conn = MagicMock()
        stale_conn.execute.side_effect = sqlite3.OperationalError("disk I/O error")

        fresh_conn = MagicMock()
        mock_initialize_db.return_value = fresh_conn

        # Inject the stale connection into module state.
        svc._DB_CONN = stale_conn
        svc._DB_PATH = "test.db"

        result = svc._get_connection("test.db")

        stale_conn.close.assert_called_once()
        mock_initialize_db.assert_called_once_with("test.db")
        assert result is fresh_conn

    @patch("data.service.initialize_db")
    def test_stale_connection_close_failure_does_not_prevent_reconnect(
        self,
        mock_initialize_db,
    ):
        """Even if close() on the stale connection raises, reconnect proceeds."""
        import data.service as svc

        svc.close_db()

        stale_conn = MagicMock()
        stale_conn.execute.side_effect = sqlite3.OperationalError("disk I/O error")
        stale_conn.close.side_effect = sqlite3.Error("already closed")

        fresh_conn = MagicMock()
        mock_initialize_db.return_value = fresh_conn

        svc._DB_CONN = stale_conn
        svc._DB_PATH = "test.db"

        result = svc._get_connection("test.db")

        stale_conn.close.assert_called_once()
        assert result is fresh_conn
