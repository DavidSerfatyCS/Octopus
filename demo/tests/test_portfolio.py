"""Unit tests for portfolio valuation and deposit growth."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

PORTFOLIO_PATH = Path(__file__).resolve().parents[1] / "portfolio.py"
_PORTFOLIO_SPEC = importlib.util.spec_from_file_location(
    "demo_portfolio", PORTFOLIO_PATH
)
assert _PORTFOLIO_SPEC is not None and _PORTFOLIO_SPEC.loader is not None
portfolio = importlib.util.module_from_spec(_PORTFOLIO_SPEC)
_PORTFOLIO_SPEC.loader.exec_module(portfolio)


def _run_portfolio(
    tmp_path: Path, portfolio_data: dict[str, object], prices_csv: str
) -> subprocess.CompletedProcess[str]:
    portfolio_file = tmp_path / "portfolio.json"
    prices_file = tmp_path / "prices.csv"
    portfolio_file.write_text(json.dumps(portfolio_data), encoding="utf-8")
    prices_file.write_text(prices_csv, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(PORTFOLIO_PATH), str(portfolio_file), str(prices_file)],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )


def _assert_output_contains(
    result: subprocess.CompletedProcess[str], expected: str
) -> None:
    message = (
        f"Expected {expected!r} in portfolio output.\n"
        f"Exit code: {result.returncode}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert result.returncode == 0, message
    assert expected in result.stdout, message


def test_months_between_counts_only_full_months():
    """Calendar-month boundaries count only complete months and never go negative."""
    assert portfolio.months_between(date(2026, 6, 1), date(2026, 12, 1)) == 6
    assert portfolio.months_between(date(2026, 1, 31), date(2026, 7, 30)) == 5
    assert portfolio.months_between(date(2026, 12, 1), date(2026, 12, 1)) == 0
    assert portfolio.months_between(date(2026, 7, 1), date(2026, 6, 1)) == 0


@pytest.mark.parametrize(
    ("start_date", "expected_value"),
    [
        ("2026-06-01", "10201.67"),
        ("2025-12-01", "10407.42"),
        ("2026-12-01", "10000.00"),
    ],
)
def test_deposit_growth_matches_hand_computed_month_values(
    tmp_path: Path, start_date: str, expected_value: str
):
    """Deposit output matches the fixed six-, twelve-, and zero-month answers."""
    result = _run_portfolio(
        tmp_path,
        {
            "deposits": [
                {
                    "name": "Savings",
                    "principal": 10000,
                    "annual_rate": 0.04,
                    "start_date": start_date,
                }
            ]
        },
        "date,symbol,price\n2026-12-01,AAPL,200\n",
    )
    _assert_output_contains(result, f"DEPOSIT Savings: ${expected_value}")


def test_stocks_and_crypto_have_expected_total_and_percentages(tmp_path: Path):
    """Stock and crypto values produce the known 5,000 total and 40/60 split."""
    result = _run_portfolio(
        tmp_path,
        {
            "stocks": [{"ticker": "AAPL", "quantity": 10}],
            "crypto": [{"symbol": "BTC", "quantity": 0.05}],
        },
        "date,symbol,price\n"
        "2026-12-01,AAPL,200\n"
        "2026-12-01,BTC,60000\n",
    )
    _assert_output_contains(result, "Total portfolio value: $5000.00")
    _assert_output_contains(result, "Stocks: 40.00%")
    _assert_output_contains(result, "Crypto: 60.00%")


def test_mixed_portfolio_has_expected_total_and_category_percentages(tmp_path: Path):
    """Stocks, crypto, and a six-month deposit match the known combined values."""
    result = _run_portfolio(
        tmp_path,
        {
            "stocks": [{"ticker": "AAPL", "quantity": 10}],
            "crypto": [{"symbol": "BTC", "quantity": 0.05}],
            "deposits": [
                {
                    "name": "Savings",
                    "principal": 10000,
                    "annual_rate": 0.04,
                    "start_date": "2026-06-01",
                }
            ],
        },
        "date,symbol,price\n"
        "2026-12-01,AAPL,200\n"
        "2026-12-01,BTC,60000\n",
    )
    _assert_output_contains(result, "DEPOSIT Savings: $10201.67")
    _assert_output_contains(result, "Total portfolio value: $15201.67")
    _assert_output_contains(result, "Stocks: 13.16%")
    _assert_output_contains(result, "Crypto: 19.73%")
    _assert_output_contains(result, "Deposits: 67.11%")


def test_valuation_uses_latest_price_date_even_when_csv_is_unsorted(tmp_path: Path):
    """Valuation selects prices on the newest date rather than the last CSV row."""
    result = _run_portfolio(
        tmp_path,
        {"stocks": [{"ticker": "AAPL", "quantity": 10}]},
        "date,symbol,price\n"
        "2026-12-01,AAPL,200\n"
        "2026-11-01,AAPL,100\n",
    )
    _assert_output_contains(result, "STOCK AAPL: $2000.00")
    _assert_output_contains(result, "Total portfolio value: $2000.00")
