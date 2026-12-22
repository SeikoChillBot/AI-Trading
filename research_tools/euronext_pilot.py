"""Isolated Euronext delayed-data research pilot; no networking or trading.

Input: one privately obtained ETF/Funds Paris daily ZIP, and an externally
verified regular-session date. The observation window is deliberately inside
the normal session (09:15–17:15 Paris), not official opening/closing prices.
Results are private observations, not proof of full tape coverage or fills.
No calls from active US/equity/crypto engines. Do not publish raw records,
prices, or derived market metrics automatically.
"""
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
import io
import zipfile
from zoneinfo import ZoneInfo

ISIN = "FR001400U5Q4"  # single predeclared research instrument, not advice
PARIS = ZoneInfo("Europe/Paris")
DELAY = timedelta(minutes=15)
WINDOW_OPEN = time(9, 15)
WINDOW_CLOSE = time(17, 15)
MAX_ZIP = 16 * 1024 * 1024
MAX_CSV = 64 * 1024 * 1024
BIN_COUNT = 32
COLUMNS = (
    "TradingDateTime", "PublicationDateTime", "MifidInstrumentID",
    "MifidPrice", "MifidQuantity", "MifidPriceNotation", "MifidCurrency",
    "MmtMarketMechanism", "MmtNegotiationIndicator", "MmtModificationIndicator",
    "MmtBenchMarkIndicator", "MmtContributionToPrice", "MmtAlgorithmicIndicator",
    "MmtPublicationMode", "Venue", "ThirdCountryTradingVenueExecution",
    "TradeUniqueIdentifier", "MissingPrice", "MmtContingentTransactionIndicator",
    "VenueOfPublication",
)
EXCLUDE_FLAGS = (
    "MmtNegotiationIndicator", "MmtBenchMarkIndicator", "MmtContributionToPrice",
    "MmtPublicationMode", "MmtContingentTransactionIndicator",
)


@dataclass(frozen=True)
class Observation:
    status: str
    day: str
    reasons: tuple[tuple[str, int], ...] = ()
    observed_bins: int = 0
    eligible_count: int = 0
    # Private observed marks only, never official or execution quotes.
    first_mark: Decimal | None = None
    last_mark: Decimal | None = None
    first_at: str | None = None
    last_at: str | None = None


def _utc(text):
    if not text.endswith("Z"):
        raise ValueError("UTC Z timestamp required")
    value = datetime.fromisoformat(text[:-1] + "+00:00")
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("UTC timestamp required")
    return value


def _positive(text):
    try:
        x = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("invalid number") from exc
    if not x.is_finite() or x <= 0:
        raise ValueError("invalid number")
    return x


def inspect_zip(payload: bytes, *, session_day: date, as_of: datetime,
                verified_regular_session: bool) -> Observation:
    """Fail closed on schema drift, unknown corrections, or incomplete windows.

    verified_regular_session must come from the actual Paris venue calendar.
    Do not set it for half-days or holidays. No automatic gap filling. Even
    status sampled_all_bins is not a vendor guarantee of complete coverage.
    """
    if type(session_day) is not date:
        return Observation("unavailable_session_not_verified", "")
    day = session_day.isoformat()
    def result(status, reasons=(), **kw):
        return Observation(status, day, tuple(sorted(reasons)), **kw)

    if session_day.weekday() >= 5 or verified_regular_session is not True:
        return result("unavailable_session_not_verified")
    if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
        return result("unavailable_cutoff")
    start = datetime.combine(session_day, WINDOW_OPEN, PARIS).astimezone(timezone.utc)
    stop = datetime.combine(session_day, WINDOW_CLOSE, PARIS).astimezone(timezone.utc)
    cutoff = as_of.astimezone(timezone.utc) - DELAY
    if cutoff < stop:
        return result("unavailable_not_closed_delayed")
    if not isinstance(payload, bytes) or len(payload) > MAX_ZIP:
        return result("unavailable_zip_limit")
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            infos = z.infolist()
            if len(infos) != 1 or infos[0].filename != "Trades_ETFSFunds.csv" or infos[0].file_size > MAX_CSV:
                return result("unavailable_zip_layout")
            with z.open(infos[0]) as raw:
                with io.TextIOWrapper(raw, encoding="utf-8-sig", errors="strict", newline="") as stream:
                    return _inspect_csv(stream, day, start, stop, cutoff)
    except (ValueError, KeyError, UnicodeError, csv.Error, RuntimeError, zipfile.BadZipFile, OSError):
        return result("unavailable_corrupt_input")


def _inspect_csv(stream, day, start, stop, cutoff):
    def result(status, reasons=(), **kw):
        return Observation(status, day, tuple(sorted(reasons)), **kw)

    notice = stream.readline()
    if "Euronext" not in notice:
        return result("unavailable_notice")
    reader = csv.DictReader(stream, strict=True)
    if reader.fieldnames != list(COLUMNS):
        return result("unavailable_schema_changed")
    seen = {}
    chosen = []
    bins = set()
    counts = Counter()
    ambiguous = False
    for row in reader:
        if None in row or any(v is None for v in row.values()):
            return result("unavailable_schema_changed")
        if row["MifidInstrumentID"] != ISIN:
            continue
        if row["Venue"] != "XPAR" or row["VenueOfPublication"] != "XPAR":
            counts["other_venue"] += 1
            continue
        traded = _utc(row["TradingDateTime"])
        published = _utc(row["PublicationDateTime"])
        if published < traded:
            return result("unavailable_time_order")
        if traded.astimezone(PARIS).date().isoformat() != day:
            counts["other_trade_date"] += 1
            continue
        if published > cutoff:
            counts["after_cutoff"] += 1
            continue
        if row["MmtModificationIndicator"] != "-":
            counts["unresolved_modification"] += 1
            ambiguous = True
            continue
        ident = row["TradeUniqueIdentifier"]
        if not ident.strip():
            return result("unavailable_missing_id")
        fingerprint = tuple(row[k] for k in COLUMNS)
        if ident in seen:
            if seen[ident] != fingerprint:
                return result("unavailable_conflicting_id")
            counts["duplicate_exact"] += 1
            continue
        seen[ident] = fingerprint
        if not start <= traded < stop:
            counts["outside_window"] += 1
            continue
        if (row["MifidCurrency"] != "EUR" or row["MifidPriceNotation"] != "MONE"
            or row["MmtMarketMechanism"] != "1" or row["MissingPrice"] not in ("", "-")
            or row["ThirdCountryTradingVenueExecution"] not in ("", "-")
            or any(row[k] not in ("", "-") for k in EXCLUDE_FLAGS)):
            counts["ineligible_flags_or_currency"] += 1
            continue
        price = _positive(row["MifidPrice"])
        _positive(row["MifidQuantity"])
        bins.add(int((traded-start).total_seconds() // (15*60)))
        chosen.append((traded, published, ident, price))
    kw = dict(observed_bins=len(bins), eligible_count=len(chosen))
    if ambiguous:
        return result("unavailable_unresolved_modification", counts.items(), **kw)
    if counts["after_cutoff"]:
        return result("unavailable_future_publication", counts.items(), **kw)
    if not chosen or bins != set(range(BIN_COUNT)):
        return result("partial_or_unavailable", counts.items(), **kw)
    chosen.sort()
    # Ambiguous equal timestamps with different prices should not be mistaken
    # for the first/last executable price.
    for boundary in (chosen[0][0], chosen[-1][0]):
        if len({x[3] for x in chosen if x[0] == boundary}) > 1:
            return result("unavailable_ambiguous_boundary", counts.items(), **kw)
    return result("sampled_all_bins_not_complete", counts.items(), **kw,
                  first_mark=chosen[0][3], last_mark=chosen[-1][3],
                  first_at=chosen[0][0].isoformat(), last_at=chosen[-1][0].isoformat())
