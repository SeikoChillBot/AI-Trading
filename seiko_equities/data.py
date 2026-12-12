"""Documented Alpaca Market Data Basic IEX API. GET market data only."""
from datetime import datetime, timedelta, timezone
import json
from math import isfinite
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
ASSETS = {"SPY": "ETF", "QQQ": "ETF", "IWM": "ETF", "XLF": "ETF",
          "AAPL": "EQUITY", "MSFT": "EQUITY"}
SOURCE = "Alpaca Market Data Basic · IEX · ajustements all"
ENDPOINT = "https://data.alpaca.markets/v2/stocks/bars"


def sessions(now):
    """XNYS core sessions only. Allow 30 minutes for the source to settle."""
    import exchange_calendars as xc
    cal = xc.get_calendar("XNYS")
    today = now.astimezone(NY).date()
    labels = cal.sessions_in_range(
        (today - timedelta(days=830)).isoformat(), today.isoformat())
    return [s.date().isoformat() for s in labels
            if cal.session_close(s).to_pydatetime() + timedelta(minutes=30) <= now]


def normalize(data, expected, out):
    if not isinstance(data.get("bars"), dict) or set(data["bars"]) - set(ASSETS):
        raise ValueError("Unexpected adjusted bars response")
    dates = set(expected)
    for symbol, rows in data["bars"].items():
        for row in rows:
            ts = datetime.fromisoformat(row["t"].replace("Z", "+00:00"))
            if ts.utcoffset() is None:
                raise ValueError("Market bar missing explicit time zone")
            day = ts.astimezone(NY).date().isoformat()
            if day not in dates:
                continue
            op, cl = row["o"], row["c"]
            if day in out[symbol] or not all(type(v) in (float, int) and isfinite(v) and v > 0
                                            for v in (op, cl)):
                raise ValueError(f"{symbol}: invalid adjusted quote for {day}")
            out[symbol][day] = (op, cl)


def _fetch(expected):
    key, secret = os.getenv("APCA_API_KEY_ID"), os.getenv("APCA_API_SECRET_KEY")
    if not key or not secret:
        raise PermissionError("Data key missing")
    start = datetime.fromisoformat(expected[0]).replace(tzinfo=NY)
    end = datetime.fromisoformat(expected[-1]).replace(tzinfo=NY) + timedelta(days=1)
    query = {"symbols": ",".join(ASSETS), "timeframe": "1Day", "adjustment": "all",
             "feed": "iex", "currency": "USD", "start": start.isoformat(), "end": end.isoformat(),
             "limit": 10000}
    out = {asset: {} for asset in ASSETS}
    seen = set()
    for _ in range(4):
        req = Request(ENDPOINT + "?" + urlencode(query), headers={
            "APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret, "Accept": "application/json",
            "User-Agent": "SeikoLab-PaperResearch/1.0"})
        # No retries through another host, proxy or feed after denied access.
        with urlopen(req, timeout=20) as res:
            data = json.load(res)
        normalize(data, expected, out)
        token = data.get("next_page_token")
        if not token:
            return out
        if not isinstance(token, str) or token in seen:
            raise ValueError("Invalid market pagination")
        seen.add(token)
        query["page_token"] = token
    raise ValueError("Incomplete market pagination")


def collect(now, *, calendar=sessions, fetch=_fetch):
    closed = calendar(now)[-500:]
    if len(closed) != 500:
        raise ValueError("Insufficient synchronized core sessions")
    bars = fetch(closed)
    if set(bars) != set(ASSETS) or any(set(data) != set(closed) for data in bars.values()):
        raise ValueError("Incomplete synchronized quotes")
    return closed, bars
