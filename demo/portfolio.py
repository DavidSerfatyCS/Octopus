#!/usr/bin/env python3
import sys
import json
import csv
from collections import defaultdict

def main():
    if len(sys.argv) != 3:
        print("Usage: portfolio.py <portfolio.json> <prices.csv>", file=sys.stderr)
        sys.exit(1)

    portfolio_file = sys.argv[1]
    prices_file = sys.argv[2]

    # Read and validate portfolio
    with open(portfolio_file, 'r') as f:
        content = f.read().strip()
        if not content:
            print("Error: portfolio file is empty", file=sys.stderr)
            sys.exit(1)
        try:
            portfolio = json.loads(content)
        except json.JSONDecodeError as e:
            print(f"Error: invalid JSON in portfolio file: {e}", file=sys.stderr)
            sys.exit(1)

    if not isinstance(portfolio, dict):
        print("Error: portfolio must be a JSON object", file=sys.stderr)
        sys.exit(1)

    # Validate top-level keys
    if 'stocks' not in portfolio:
        print("Error: portfolio missing 'stocks' key", file=sys.stderr)
        sys.exit(1)
    if 'crypto' not in portfolio:
        print("Error: portfolio missing 'crypto' key", file=sys.stderr)
        sys.exit(1)
    if 'deposits' not in portfolio:
        print("Error: portfolio missing 'deposits' key", file=sys.stderr)
        sys.exit(1)

    if not isinstance(portfolio['stocks'], list):
        print("Error: 'stocks' must be a list", file=sys.stderr)
        sys.exit(1)
    if not isinstance(portfolio['crypto'], list):
        print("Error: 'crypto' must be a list", file=sys.stderr)
        sys.exit(1)
    if not isinstance(portfolio['deposits'], list):
        print("Error: 'deposits' must be a list", file=sys.stderr)
        sys.exit(1)

    for i, stock in enumerate(portfolio['stocks']):
        if not isinstance(stock, dict):
            print(f"Error: stocks[{i}] is not an object", file=sys.stderr)
            sys.exit(1)
        if 'ticker' not in stock:
            print(f"Error: stocks[{i}] missing 'ticker'", file=sys.stderr)
            sys.exit(1)
        if 'quantity' not in stock:
            print(f"Error: stocks[{i}] missing 'quantity'", file=sys.stderr)
            sys.exit(1)
        if not isinstance(stock['quantity'], (int, float)):
            print(f"Error: stocks[{i}] 'quantity' must be a number", file=sys.stderr)
            sys.exit(1)

    for i, coin in enumerate(portfolio['crypto']):
        if not isinstance(coin, dict):
            print(f"Error: crypto[{i}] is not an object", file=sys.stderr)
            sys.exit(1)
        if 'symbol' not in coin:
            print(f"Error: crypto[{i}] missing 'symbol'", file=sys.stderr)
            sys.exit(1)
        if 'quantity' not in coin:
            print(f"Error: crypto[{i}] missing 'quantity'", file=sys.stderr)
            sys.exit(1)
        if not isinstance(coin['quantity'], (int, float)):
            print(f"Error: crypto[{i}] 'quantity' must be a number", file=sys.stderr)
            sys.exit(1)

    # Read prices CSV; find the latest date first
    all_prices = {}  # symbol -> list of (date, price)
    with open(prices_file, 'r', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != ['date', 'symbol', 'price']:
            print("Error: prices CSV must have columns: date,symbol,price", file=sys.stderr)
            sys.exit(1)
        for row in reader:
            date_str = row['date'].strip()
            symbol = row['symbol'].strip()
            try:
                price = float(row['price'].strip())
            except ValueError:
                print(f"Error: invalid price '{row['price'].strip()}' in prices CSV", file=sys.stderr)
                sys.exit(1)
            if symbol not in all_prices:
                all_prices[symbol] = []
            all_prices[symbol].append((date_str, price))

    if not all_prices:
        print("Error: prices CSV is empty", file=sys.stderr)
        sys.exit(1)

    # Find the latest (most recent) date overall
    latest_date = max(date for prices_list in all_prices.values() for date, _ in prices_list)

    # For each symbol, get the price on the latest date (must exist on that exact date)
    latest_prices = {}
    for symbol, prices_list in all_prices.items():
        price_on_date = None
        for date_str, price in prices_list:
            if date_str == latest_date:
                price_on_date = price
                break
        if price_on_date is not None:
            latest_prices[symbol] = price_on_date
        # else symbol not priced on latest date, we ignore (will show warning later)

    # Compute portfolio value by category
    stock_value = 0.0
    crypto_value = 0.0
    asset_lines = []

    # Process stocks
    for stock in portfolio['stocks']:
        ticker = stock['ticker']
        qty = stock['quantity']
        if ticker not in latest_prices:
            print(f"Warning: no price on {latest_date} for ticker '{ticker}', skipping", file=sys.stderr)
            continue
        price = latest_prices[ticker]
        value = qty * price
        stock_value += value
        asset_lines.append((f"Stock {ticker}", qty, price, value))

    # Process crypto
    for coin in portfolio['crypto']:
        symbol = coin['symbol']
        qty = coin['quantity']
        if symbol not in latest_prices:
            print(f"Warning: no price on {latest_date} for crypto '{symbol}', skipping", file=sys.stderr)
            continue
        price = latest_prices[symbol]
        value = qty * price
        crypto_value += value
        asset_lines.append((f"Crypto {symbol}", qty, price, value))

    total_value = stock_value + crypto_value

    # Print results
    print(f"Valuation Date: {latest_date}")
    print()
    for label, qty, price, value in asset_lines:
        print(f"{label}: {qty} units x ${price:.2f} = ${value:.2f}")
    print()
    print(f"Total portfolio value: ${total_value:.2f}")
    print()

    # Category percentages
    if total_value > 0:
        stock_pct = (stock_value / total_value) * 100
        crypto_pct = (crypto_value / total_value) * 100
    else:
        stock_pct = 0.0
        crypto_pct = 0.0

    print(f"Stocks:  ${stock_value:.2f} ({stock_pct:.2f}%)")
    print(f"Crypto:  ${crypto_value:.2f} ({crypto_pct:.2f}%)")

if __name__ == '__main__':
    main()
