#!/usr/bin/env python3
"""PSE stock research agent for execution on DragonFi.

For each PSE ticker it pulls a full quote + technicals + valuation
snapshot (TradingView's PSE feed), scores the stock on trend,
momentum, value and liquidity, and writes a BUY / HOLD / SELL report
with the reasons, key levels, and the DragonFi ticket math (board
lot, minimum order value, round-trip cost). It recommends only —
orders are placed by the account holder in DragonFi.

Usage:
  python3 analyze.py BDO SM ALI
  python3 analyze.py --watchlist watchlist.txt
Reports are printed and saved under reports/.
"""

import json
import math
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

FIELDS = [
    "name", "description", "sector", "industry", "close", "change",
    "change_abs", "volume", "average_volume_30d_calc", "Value.Traded",
    "RSI", "Stoch.K", "Stoch.D", "ADX", "MACD.macd", "MACD.signal",
    "SMA20", "SMA50", "SMA100", "SMA200", "EMA20", "EMA50", "EMA200",
    "Recommend.All", "Recommend.MA", "Recommend.Other",
    "price_52_week_high", "price_52_week_low", "market_cap_basic",
    "price_earnings_ttm", "price_book_ratio", "dividends_yield",
    "Perf.1M", "Perf.3M", "Perf.6M", "Perf.Y",
]

ROOT = Path(__file__).resolve().parent


def fetch(ticker):
    url = ("https://scanner.tradingview.com/symbol?symbol=PSE:"
           + ticker.upper() + "&fields=" + ",".join(FIELDS))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def board_lot(price):
    # PSE board lot table (DragonFi confirms the lot at order time).
    for cap, lot in [(0.05, 10000), (0.25, 5000), (0.50, 1000),
                     (5.0, 100), (10.0, 100), (20.0, 50), (50.0, 20),
                     (100.0, 10), (200.0, 10), (500.0, 5), (1000.0, 5)]:
        if price < cap:
            return lot
    return 5


def score(d):
    """Return (total, parts, bulls, bears). Total in [-1, 1]."""
    bulls, bears = [], []
    close = d["close"]

    # --- Trend (max 0.40) ---
    trend = 0.0
    sma = {k: d.get(k) for k in ("SMA20", "SMA50", "SMA200")}
    if all(sma.values()):
        if close > sma["SMA20"] > sma["SMA50"]:
            trend += 0.16
            bulls.append("price above the 20- and 50-day averages, short trend up")
        elif close < sma["SMA20"] < sma["SMA50"]:
            trend -= 0.16
            bears.append("price below the 20- and 50-day averages, short trend down")
        elif close > sma["SMA20"]:
            trend += 0.07
            bulls.append("price holding above its 20-day average")
        else:
            trend -= 0.07
            bears.append("price under its 20-day average")
        if sma["SMA50"] > sma["SMA200"]:
            trend += 0.12
            bulls.append("50-day above the 200-day average (long trend up)")
        else:
            trend -= 0.12
            bears.append("50-day below the 200-day average (long trend down)")
        dist200 = (close / sma["SMA200"] - 1) * 100
        trend += max(-0.12, min(0.12, dist200 / 100.0))
        if dist200 > 3:
            bulls.append(f"trading {dist200:.1f}% above the 200-day average")
        elif dist200 < -3:
            bears.append(f"trading {abs(dist200):.1f}% below the 200-day average")
    adx = d.get("ADX") or 0
    if adx >= 25:
        bulls.append(f"trend has strength (ADX {adx:.0f})") if trend > 0 else \
            bears.append(f"downtrend has strength (ADX {adx:.0f})")

    # --- Momentum (max 0.30) ---
    mom = 0.0
    rsi = d.get("RSI")
    if rsi is not None:
        if rsi < 30:
            mom += 0.10
            bulls.append(f"RSI {rsi:.0f} — oversold, prone to a bounce")
        elif rsi > 70:
            mom -= 0.12
            bears.append(f"RSI {rsi:.0f} — overbought, extended")
        elif 50 <= rsi <= 65:
            mom += 0.06
            bulls.append(f"RSI {rsi:.0f} — healthy momentum zone")
        elif rsi < 42:
            mom -= 0.05
            bears.append(f"RSI {rsi:.0f} — momentum soft")
    macd, sig = d.get("MACD.macd"), d.get("MACD.signal")
    if macd is not None and sig is not None:
        if macd > sig:
            mom += 0.09
            bulls.append("MACD above its signal line")
        else:
            mom -= 0.09
            bears.append("MACD below its signal line")
    for label, key in [("1-month", "Perf.1M"), ("3-month", "Perf.3M")]:
        p = d.get(key)
        if p is not None:
            mom += max(-0.05, min(0.05, p / 200.0))
            if p > 8:
                bulls.append(f"{label} performance strong (+{p:.1f}%)")
            elif p < -8:
                bears.append(f"{label} performance weak ({p:.1f}%)")

    # --- Value (max 0.20) ---
    val = 0.0
    pe = d.get("price_earnings_ttm")
    if pe and pe > 0:
        if pe < 9:
            val += 0.10
            bulls.append(f"P/E {pe:.1f} — cheap against PSE norms")
        elif pe < 15:
            val += 0.04
            bulls.append(f"P/E {pe:.1f} — reasonably priced")
        elif pe > 25:
            val -= 0.10
            bears.append(f"P/E {pe:.1f} — expensive; priced for growth")
        elif pe > 18:
            val -= 0.04
            bears.append(f"P/E {pe:.1f} — on the pricey side")
    pb = d.get("price_book_ratio")
    if pb and pb > 0:
        if pb < 1.0:
            val += 0.05
            bulls.append(f"price/book {pb:.2f} — below book value")
        elif pb > 3.5:
            val -= 0.05
            bears.append(f"price/book {pb:.2f} — rich against assets")
    dy = d.get("dividends_yield")
    if dy:
        if dy >= 4:
            val += 0.05
            bulls.append(f"dividend yield {dy:.1f}% — pays you to wait")
        elif dy >= 2.5:
            val += 0.02
            bulls.append(f"dividend yield {dy:.1f}%")

    # --- Liquidity & range (max 0.10) ---
    liq = 0.0
    vt = d.get("Value.Traded") or 0
    if vt >= 20_000_000:
        liq += 0.05
        bulls.append(f"liquid — ₱{vt/1e6:.0f}M traded today")
    elif vt < 1_000_000:
        liq -= 0.05
        bears.append(f"thinly traded — ₱{vt/1e6:.1f}M today; expect wide spreads")
    hi, lo = d.get("price_52_week_high"), d.get("price_52_week_low")
    pos = None
    if hi and lo and hi > lo:
        pos = (close - lo) / (hi - lo) * 100
        if pos < 20:
            liq += 0.03
            bulls.append(f"near its 52-week low (₱{lo:.2f}) — beaten down")
        elif pos > 92:
            liq -= 0.04
            bears.append(f"near its 52-week high (₱{hi:.2f}) — little headroom")
    total = trend + mom + val + liq
    parts = {"trend": trend, "momentum": mom, "value": val, "liquidity": liq}
    return total, parts, bulls, bears, pos


def verdict(total):
    if total >= 0.30:
        return "BUY"
    if total >= 0.10:
        return "ACCUMULATE (weak buy)"
    if total > -0.10:
        return "HOLD"
    if total > -0.30:
        return "REDUCE (weak sell)"
    return "SELL"


def report(ticker, d):
    total, parts, bulls, bears, pos = score(d)
    v = verdict(total)
    close = d["close"]
    lot = board_lot(close)
    lines = []
    lines.append(f"# {ticker} — {d.get('description') or ''}")
    lines.append(f"{d.get('sector') or ''} · {d.get('industry') or ''}")
    lines.append("")
    lines.append(f"**Recommendation: {v}** (score {total:+.2f} on a −1…+1 scale)")
    lines.append("")
    lines.append(f"- Last price: **₱{close:,.2f}** ({d.get('change'):+.2f}% today), "
                 f"volume {d.get('volume'):,} vs 30-day avg "
                 f"{(d.get('average_volume_30d_calc') or 0):,.0f}")
    if d.get("price_52_week_high"):
        lines.append(f"- 52-week range: ₱{d['price_52_week_low']:,.2f} – "
                     f"₱{d['price_52_week_high']:,.2f}"
                     + (f" (now at {pos:.0f}% of the range)" if pos is not None else ""))
    if d.get("price_earnings_ttm"):
        lines.append(f"- Valuation: P/E {d['price_earnings_ttm']:.1f}"
                     + (f", P/B {d['price_book_ratio']:.2f}" if d.get('price_book_ratio') else "")
                     + (f", dividend yield {d['dividends_yield']:.1f}%" if d.get('dividends_yield') else ""))
    lines.append(f"- Trend lines: SMA20 ₱{d['SMA20']:,.2f} · SMA50 ₱{d['SMA50']:,.2f} · "
                 f"SMA200 ₱{d['SMA200']:,.2f}; RSI {d['RSI']:.0f}, ADX {d['ADX']:.0f}")
    lines.append(f"- Score parts: trend {parts['trend']:+.2f}, momentum "
                 f"{parts['momentum']:+.2f}, value {parts['value']:+.2f}, "
                 f"liquidity {parts['liquidity']:+.2f}")
    lines.append("")
    lines.append("**For:**")
    lines.extend(f"- {b}" for b in bulls) if bulls else lines.append("- (nothing strong)")
    lines.append("")
    lines.append("**Against:**")
    lines.extend(f"- {b}" for b in bears) if bears else lines.append("- (nothing strong)")
    lines.append("")
    lines.append(f"**On DragonFi:** board lot {lot} shares → minimum ticket "
                 f"≈ ₱{close * lot:,.0f}. All-in round-trip cost ≈ 1.2% "
                 f"(0.25% commission + VAT/fees, 0.6% sell tax), so the stock "
                 f"must rise ~1.2% before a trade breaks even.")
    lines.append("")
    lines.append("_Research output, not licensed financial advice. "
                 "Verify price and lot in DragonFi before ordering._")
    return "\n".join(lines), v, total


def main(argv):
    tickers = []
    if "--watchlist" in argv:
        i = argv.index("--watchlist")
        text = Path(argv[i + 1]).read_text()
        tickers = [t.strip().upper() for t in text.replace(",", " ").split()
                   if t.strip() and not t.startswith("#")]
    else:
        tickers = [a.upper() for a in argv if not a.startswith("--")]
    if not tickers:
        print(__doc__)
        return 1
    stamp = datetime.now().strftime("%Y-%m-%d")
    outdir = ROOT / "reports"
    outdir.mkdir(exist_ok=True)
    summary = []
    for t in tickers:
        try:
            d = fetch(t)
        except Exception as e:
            print(f"{t}: fetch failed ({e})")
            continue
        if not d or d.get("close") is None:
            print(f"{t}: no data (check the ticker)")
            continue
        text, v, total = report(t, d)
        (outdir / f"{stamp}-{t}.md").write_text(text)
        print(text)
        print("\n" + "=" * 70 + "\n")
        summary.append((t, v, total))
    if len(summary) > 1:
        print("SUMMARY")
        for t, v, total in sorted(summary, key=lambda x: -x[2]):
            print(f"  {t:<8} {v:<24} {total:+.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
