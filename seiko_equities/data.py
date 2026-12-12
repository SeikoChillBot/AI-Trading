"""Free daily US equities source, calendar-gated and fail-closed."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from math import isfinite
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
ASSETS = {"SPY": "ETF", "QQQ": "ETF", "IWM": "ETF", "XLF": "ETF",
          "AAPL": "EQUITY", "MSFT": "EQUITY"}
HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")


def sessions(now):
    """XNYS core sessions only. Allow 30 minutes for the source to settle."""
    import exchange_calendars as xc
    cal = xc.get_calendar("XNYS")
    today = now.astimezone(NY).date()
    labels = cal.sessions_in_range(
        (today - timedelta(days=830)).isoformat(), today.isoformat())
    return [s.date().isoformat() for s in labels
            if cal.session_close(s).to_pydatetime() + timedelta(minutes=30) <= now]


def normalize(symbol, data, expected):
    result = data["chart"]["result"]
    if data["chart"]["error"] or len(result) != 1:
        raise ValueError(f"{symbol}: invalid chart response")
    item = result[0]
    meta = item["meta"]
    if (meta["symbol"] != symbol or meta["currency"] != "USD"
            or meta["exchangeTimezoneName"] != "America/New_York"
            or meta["instrumentType"] != ASSETS[symbol]):
        raise ValueError(f"{symbol}: unexpected quote metadata")
    ticks = item["timestamp"]
    quote = item["indicators"]["quote"][0]
    adj = item["indicators"]["adjclose"][0]["adjclose"]
    if not (len(ticks) == len(quote["open"]) == len(quote["close"]) == len(adj)):
        raise ValueError(f"{symbol}: incomplete adjusted quote")
    dates = set(expected)
    out = {}
    for ts, op, cl, adjusted in zip(ticks, quote["open"], quote["close"], adj):
        day = datetime.fromtimestamp(ts, timezone.utc).astimezone(NY).date().isoformat()
        if day not in dates:
            continue
        if day in out or not all(type(v) in (float, int) and isfinite(v) and v > 0
                                 for v in (op, cl, adjusted)):
            raise ValueError(f"{symbol}: missing, duplicate or invalid adjusted quote for {day}")
        # Dividend/split adjustment scales a whole session by one factor.
        # This is a total-return index, not an actual executable quote.
        out[day] = (op * adjusted / cl, adjusted)
    return out


def _fetch(symbol, expected, hosts=HOSTS):
    start = datetime.fromisoformat(expected[0]).replace(tzinfo=timezone.utc) - timedelta(days=1)
    end = datetime.fromisoformat(expected[-1]).replace(tzinfo=timezone.utc) + timedelta(days=2)
    for host in hosts:
        url = (f"https://{host}/v8/finance/chart/{symbol}?interval=1d"
               f"&period1={int(start.timestamp())}&period2={int(end.timestamp())}"
               "&events=div%2Csplits&includeAdjustedClose=true")
        try:
            req = Request(url, headers={"User-Agent": "SeikoLab-PaperResearch/1.0", "Accept": "application/json"})
            with urlopen(req, timeout=16) as res:
                out = normalize(symbol, json.load(res), expected)
            if set(out) == set(expected):
                return out
        except HTTPError as exc:
            if exc.code in (401, 403, 429):
                raise PermissionError(f"{symbol}: provider denied or rate-limited the request") from exc
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            pass
    raise ValueError(f"{symbol}: adjusted feed unavailable, missing session or wrong currency")


def collect(now, *, calendar=sessions, fetch=_fetch):
    closed = calendar(now)[-500:]
    if len(closed) != 500:
        raise ValueError("Insufficient synchronized core sessions")
    with ThreadPoolExecutor(max_workers=3) as pool:
        bars = dict(zip(ASSETS, pool.map(lambda s: fetch(s, closed), ASSETS)))
    if any(set(data) != set(closed) for data in bars.values()):
        raise ValueError("Incomplete synchronized quotes")
    return closed, bars
