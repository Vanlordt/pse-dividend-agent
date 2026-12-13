# PSE Dividend Agent

A small, dependency-free Python research agent for Philippine Stock Exchange (PSE) dividend and REIT investing. It pulls public market data (TradingView's PSE feed), scores stocks, and writes plain-language reports. It recommends only — you place your own orders with your broker.

Built by [Alain Van Tio](https://github.com/Vanlordt) with AI assistance, and used daily to run a weekday dividend digest.

## What it does

- **`analyze.py`** — For each ticker: quote, technicals (RSI, MACD, moving averages), valuation snapshot, a composite score (trend / momentum / value / liquidity), and a BUY / ACCUMULATE / HOLD / REDUCE / SELL verdict with reasons and key levels.
- **`dividend_scan.py`** — Sweeps the full PSE list (~250 listings), ranks dividend payers by trailing yield, and can estimate annual dividend income for holdings you configure.
- **`watchlist.txt`** — Example watchlist focused on REITs and high-dividend names. Edit freely.

## Usage

```bash
python3 analyze.py BDO SM ALI
python3 analyze.py --watchlist watchlist.txt
python3 dividend_scan.py
```

No third-party packages required — Python 3 standard library only.

## Notes

- Data is public market data; verdicts are a screening aid, not financial advice.
- DDMP REIT trades as `DDMPR` on the data feed.
- To estimate your own dividend income, set `HOLDINGS = {"TICKER": shares}` in `dividend_scan.py`.

## License

MIT
