import json
import sys
from datetime import datetime
from collections import defaultdict

def months_between(start, end):
    # Count full calendar months from start to end
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return months if months > 0 else 0

def main():
    if len(sys.argv) != 3:
        print("Usage: python portfolio.py <portfolio.json> <prices.csv>")
        sys.exit(1)

    portfolio_file = sys.argv[1]
    prices_file = sys.argv[2]

    with open(portfolio_file, 'r') as f:
        portfolio = json.load(f)

    # Read CSV and find latest date
    csv_data = {}
    latest_date = None
    with open(prices_file, 'r') as f:
        lines = f.readlines()
        for line in lines[1:]:  # skip header
            line = line.strip()
            if not line:
                continue
            parts = line.split(',')
            date_str, symbol, price_str = parts[0], parts[1], parts[2]
            date = datetime.strptime(date_str, '%Y-%m-%d')
            if latest_date is None or date > latest_date:
                latest_date = date
            csv_data[(date_str, symbol)] = float(price_str)

    if latest_date is None:
        print("No price data found.")
        sys.exit(1)

    latest_date_str = latest_date.strftime('%Y-%m-%d')

    stock_items = portfolio.get('stocks', [])
    crypto_items = portfolio.get('crypto', [])
    deposit_items = portfolio.get('deposits', [])

    total = 0.0
    stock_total = 0.0
    crypto_total = 0.0
    deposit_total = 0.0

    # Stocks
    for item in stock_items:
        ticker = item['ticker']
        qty = item['quantity']
        price = csv_data.get((latest_date_str, ticker))
        if price is None:
            print(f"Warning: No price for {ticker} on {latest_date_str}")
            continue
        value = qty * price
        stock_total += value
        total += value
        print(f"STOCK {ticker}: ${value:.2f}")

    # Crypto
    for item in crypto_items:
        symbol = item['symbol']
        qty = item['quantity']
        price = csv_data.get((latest_date_str, symbol))
        if price is None:
            print(f"Warning: No price for {symbol} on {latest_date_str}")
            continue
        value = qty * price
        crypto_total += value
        total += value
        print(f"CRYPTO {symbol}: ${value:.2f}")

    # Deposits
    for item in deposit_items:
        name = item['name']
        principal = item['principal']
        annual_rate = item['annual_rate']
        start_date_str = item['start_date']
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        n = months_between(start_date, latest_date)
        value = principal * (1 + annual_rate / 12) ** n
        value = round(value, 2)
        deposit_total += value
        total += value
        print(f"DEPOSIT {name}: ${value:.2f}")

    print(f"\nTotal portfolio value: ${total:.2f}")
    if total > 0:
        stock_pct = (stock_total / total) * 100
        crypto_pct = (crypto_total / total) * 100
        deposit_pct = (deposit_total / total) * 100
        print(f"\nCategory percentages:")
        print(f"  Stocks: {stock_pct:.2f}%")
        print(f"  Crypto: {crypto_pct:.2f}%")
        print(f"  Deposits: {deposit_pct:.2f}%")

if __name__ == '__main__':
    main()
