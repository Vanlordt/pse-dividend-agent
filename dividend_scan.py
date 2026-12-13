#!/usr/bin/env python3
"""DragonFi dividend scanner — full-PSE dividend sweep for Alain.

Scans every PSE listing on TradingView's feed and answers three
questions for a dividend investor executing on DragonFi:

  1. Who pays?        — every payer ranked by trailing dividend yield,
                        with last dividend per share and last ex-date.
  2. Who pays soon?   — payers whose last ex-date was about a quarter
                        (REITs, banks) or about a year (annual payers)
                        ago, so the next ex-date is likely near. These
                        are ESTIMATES from the payment rhythm, not
                        declarations — always confirm on PSE Edge.
  3. What do I hold?  — the watchlist + holdings view: yield, last
                        dividend, and income math per board lot.

DragonFi ticket math (board lot, minimum ticket, income per lot)
reuses the board-lot table from analyze.py. It recommends nothing —
it scans and ranks; Alain verifies declarations and orders himself.

Usage:
  python3 dividend_scan.py            # full scan, prints + saves
  python3 dividend_scan.py --min-yield 4
Outputs: dividends/scan-YYYY-MM-DD.json and .md
"""

import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze import board_lot  # noqa: E402  (PSE board-lot table)

ROOT = Path(__file__).resolve().parent
COLUMNS = [
    "name", "description", "sector", "close", "change", "volume",
    "Value.Traded", "market_cap_basic", "price_earnings_ttm",
    "dividends_yield", "dividend_amount_recent", "dividend_ex_date_recent",
    "dividends_per_share_fq",
]
HOLDINGS = {}  # optional: {"TICKER": shares} to estimate your annual dividend income


def fetch_all():
    body = json.dumps({
        "columns": COLUMNS,
        "range": [0, 400],
        "sort": {"sortBy": "dividends_yield", "sortOrder": "desc"},
    }).encode()
    req = urllib.request.Request(
        "https://scanner.tradingview.com/philippines/scan", data=body,
        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        out = json.loads(r.read().decode())
    rows = []
    for item in out["data"]:
        d = dict(zip(COLUMNS, item["d"]))
        d["ticker"] = item["s"].replace("PSE:", "")
        rows.append(d)
    return rows


def watchlist():
    wl = set()
    for name in ("watchlist.txt", "watchlist-psei.txt"):
        p = ROOT / name
        if p.exists():
            wl |= {t.strip().upper() for t in
                   p.read_text().replace(",", " ").split()
                   if t.strip() and not t.startswith("#")}
    return wl


def months_since(ts, now):
    if not ts:
        return None
    return (now - datetime.fromtimestamp(ts, tz=timezone.utc)) \
        .days / 30.44


def rhythm_flag(months):
    """Guess the next ex-date window from the last one. Estimate only."""
    if months is None:
        return ""
    if 2.3 <= months <= 3.8:
        return "quarterly rhythm — next ex-date likely near"
    if 5.3 <= months <= 6.8:
        return "semi-annual rhythm — next ex-date likely near"
    if 10.5 <= months <= 13.5:
        return "annual rhythm — next ex-date likely near"
    return ""


def main(argv):
    min_yield = 0.0
    if "--min-yield" in argv:
        min_yield = float(argv[argv.index("--min-yield") + 1])
    now = datetime.now(timezone.utc)
    rows = fetch_all()
    wl = watchlist()

    payers = []
    for d in rows:
        y = d.get("dividends_yield") or 0
        amt = d.get("dividend_amount_recent") or 0
        if y <= 0 and amt <= 0:
            continue
        close = d.get("close") or 0
        if close <= 0:
            continue
        months = months_since(d.get("dividend_ex_date_recent"), now)
        lot = board_lot(close)
        payers.append({
            "ticker": d["ticker"],
            "name": d.get("description") or "",
            "sector": d.get("sector") or "",
            "close": close,
            "change": d.get("change"),
            "yield_pct": round(y, 2),
            "last_div": amt,
            "last_ex": (datetime.fromtimestamp(
                d["dividend_ex_date_recent"], tz=timezone.utc)
                .strftime("%Y-%m-%d") if d.get("dividend_ex_date_recent")
                else None),
            "months_since_ex": round(months, 1) if months is not None else None,
            "rhythm": rhythm_flag(months),
            "value_traded": d.get("Value.Traded") or 0,
            "pe": d.get("price_earnings_ttm"),
            "board_lot": lot,
            "min_ticket": round(close * lot, 2),
            "income_per_lot_year": round(close * lot * y / 100, 2),
            "in_watchlist": d["ticker"] in wl,
            "held_shares": HOLDINGS.get(d["ticker"], 0),
        })
    payers.sort(key=lambda p: -p["yield_pct"])
    shown = [p for p in payers if p["yield_pct"] >= min_yield]
    due = [p for p in payers if p["rhythm"]]
    mine = [p for p in payers if p["in_watchlist"] or p["held_shares"]]

    stamp = datetime.now().strftime("%Y-%m-%d")
    outdir = ROOT / "dividends"
    outdir.mkdir(exist_ok=True)
    payload = {"scanned_at": now.isoformat(), "universe": len(rows),
               "payers": payers}
    (outdir / f"scan-{stamp}.json").write_text(json.dumps(payload, indent=1))

    lines = []
    lines.append(f"# PSE dividend scan — {stamp}")
    lines.append(f"Universe: {len(rows)} listings · dividend payers: "
                 f"{len(payers)} · prices are the latest TradingView close.")
    lines.append("")
    lines.append(f"## Top yielders (showing {len(shown)})")
    lines.append("| Ticker | Price ₱ | Yield % | Last div ₱ | Last ex-date | "
                 "Min ticket ₱ | Income/lot/yr ₱ |")
    lines.append("|---|---|---|---|---|---|---|")
    for p in shown[:40]:
        lines.append(
            f"| {p['ticker']} | {p['close']:,.2f} | {p['yield_pct']:.2f} | "
            f"{p['last_div']:.4f} | {p['last_ex'] or '—'} | "
            f"{p['min_ticket']:,.0f} | {p['income_per_lot_year']:,.0f} |")
    lines.append("")
    lines.append("## Possibly due soon (rhythm estimate — verify on PSE Edge)")
    if due:
        for p in sorted(due, key=lambda p: -p["yield_pct"]):
            lines.append(f"- **{p['ticker']}** — yield {p['yield_pct']:.2f}%, "
                         f"last ex {p['last_ex']} ({p['months_since_ex']} mo "
                         f"ago): {p['rhythm']}")
    else:
        lines.append("- none flagged this scan")
    lines.append("")
    lines.append("## Watchlist & holdings")
    for p in sorted(mine, key=lambda p: -p["yield_pct"]):
        held = (f" · held {p['held_shares']:,} shares ≈ "
                f"₱{p['held_shares'] * p['close'] * p['yield_pct'] / 100:,.0f}/yr"
                if p["held_shares"] else "")
        lines.append(f"- **{p['ticker']}** — ₱{p['close']:,.2f}, yield "
                     f"{p['yield_pct']:.2f}%, last div ₱{p['last_div']:.4f} "
                     f"(ex {p['last_ex'] or '—'}){held}")
    lines.append("")
    lines.append("_Scan output, not licensed financial advice. Yields are "
                 "trailing (TradingView). Confirm any declaration, ex-date "
                 "and amount on PSE Edge before ordering in DragonFi._")
    text = "\n".join(lines)
    (outdir / f"scan-{stamp}.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
