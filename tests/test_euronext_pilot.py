from datetime import datetime, date, timedelta, timezone
from decimal import Decimal
import csv
import io
import unittest
import zipfile

from research_tools.euronext_pilot import COLUMNS, ISIN, PARIS, inspect_zip

DAY = date(2026, 12, 22)
AS_OF = datetime(2026, 12, 23, 7, 30, tzinfo=timezone.utc)

def rows(day=DAY):
    start=datetime.combine(day, datetime.min.time().replace(hour=9,minute=15),PARIS)
    result=[]
    for i in range(32):
        traded=(start+timedelta(minutes=15*i+1)).astimezone(timezone.utc)
        r=dict.fromkeys(COLUMNS,"-")
        r.update(TradingDateTime=traded.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                 PublicationDateTime=(traded+timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                 MifidInstrumentID=ISIN, MifidPrice=str(Decimal("6")+Decimal(i)/100),
                 MifidQuantity="10", MifidPriceNotation="MONE", MifidCurrency="EUR",
                 MmtMarketMechanism="1", Venue="XPAR", VenueOfPublication="XPAR",
                 TradeUniqueIdentifier=f"synthetic-{i}", MissingPrice="",
                 ThirdCountryTradingVenueExecution="")
        result.append(r)
    return result

def archive(rs, columns=COLUMNS, filename="Trades_ETFSFunds.csv"):
    out=io.StringIO(newline="")
    out.write("Synthetic fixture label Euronext — not market data\n")
    writer=csv.DictWriter(out,fieldnames=columns,extrasaction="ignore",lineterminator="\n")
    writer.writeheader(); writer.writerows(rs)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(filename,out.getvalue())
    return buf.getvalue()

def inspect(rs, **kw):
    opts=dict(session_day=DAY,as_of=AS_OF,verified_regular_session=True)
    opts.update(kw)
    return inspect_zip(archive(rs),**opts)

class PilotTests(unittest.TestCase):
    def test_all_bins_and_sorting(self):
        r=inspect(list(reversed(rows())))
        self.assertEqual(r.status,"sampled_all_bins_not_complete")
        self.assertEqual(r.observed_bins,32)
        self.assertEqual(r.first_mark,Decimal("6"))
        self.assertEqual(r.last_mark,Decimal("6.31"))

    def test_gap_is_not_zero_or_a_mark(self):
        xs=rows(); xs.pop(10)
        r=inspect(xs)
        self.assertEqual(r.status,"partial_or_unavailable")
        self.assertEqual(r.observed_bins,31)
        self.assertIsNone(r.first_mark); self.assertIsNone(r.last_mark)

    def test_exact_duplicate_dedup(self):
        xs=rows(); xs.append(dict(xs[0]))
        r=inspect(xs)
        self.assertEqual(r.eligible_count,32)
        self.assertEqual(dict(r.reasons)["duplicate_exact"],1)

    def test_conflict_rejected(self):
        xs=rows(); xs.append(dict(xs[0],MifidPrice="7"))
        self.assertEqual(inspect(xs).status,"unavailable_conflicting_id")

    def test_correction_rejected(self):
        xs=rows(); xs.append(dict(xs[0],MmtModificationIndicator="C"))
        self.assertEqual(inspect(xs).status,"unavailable_unresolved_modification")

    def test_filter_venue_currency_and_flags(self):
        for changes in (dict(Venue="XAMS"),dict(MifidCurrency="USD"),
                        dict(MmtMarketMechanism="3"),dict(MmtContributionToPrice="X"),
                        dict(MissingPrice="PNDG"),dict(MmtBenchMarkIndicator="B"),
                        dict(MmtPublicationMode="1")):
            with self.subTest(changes=changes):
                xs=rows(); xs[10].update(changes)
                self.assertEqual(inspect(xs).status,"partial_or_unavailable")

    def test_time_cutoff(self):
        xs=rows(); xs[0]["PublicationDateTime"]="2026-12-23T07:20:00Z"
        self.assertEqual(inspect(xs).status,"unavailable_future_publication")
        self.assertEqual(inspect(rows(),as_of=datetime(2026,12,22,16,20,tzinfo=timezone.utc)).status,
                         "unavailable_not_closed_delayed")

    def test_explicit_closed_calendar(self):
        self.assertEqual(inspect(rows(),verified_regular_session=False).status,
                         "unavailable_session_not_verified")
        self.assertEqual(inspect(rows(),session_day=date(2026,12,26)).status,
                         "unavailable_session_not_verified")

    def test_dst(self):
        day=date(2026,7,1)
        r=inspect(rows(day),session_day=day,as_of=datetime(2026,7,2,7,tzinfo=timezone.utc))
        self.assertEqual(r.status,"sampled_all_bins_not_complete")
        self.assertIn("T07:16:",r.first_at)

    def test_other_date(self):
        self.assertEqual(inspect(rows(date(2026,12,21))).status,"partial_or_unavailable")

    def test_corrupt_schema_and_layout(self):
        opts=dict(session_day=DAY,as_of=AS_OF,verified_regular_session=True)
        self.assertEqual(inspect_zip(b"invalid",**opts).status,"unavailable_corrupt_input")
        self.assertEqual(inspect_zip(archive(rows(),columns=COLUMNS[:-1]),**opts).status,
                         "unavailable_schema_changed")
        self.assertEqual(inspect_zip(archive(rows(),filename="unsafe.csv"),**opts).status,
                         "unavailable_zip_layout")

    def test_invalid_prices_and_time(self):
        xs=rows(); xs[0]["MifidPrice"]="NaN"
        self.assertEqual(inspect(xs).status,"unavailable_corrupt_input")
        xs=rows(); xs[0]["PublicationDateTime"]="2026-12-22T00:00:00Z"
        self.assertEqual(inspect(xs).status,"unavailable_time_order")

    def test_boundary_timestamp_ambiguity(self):
        xs=rows(); xs.append(dict(xs[0],TradeUniqueIdentifier="other",MifidPrice="7"))
        self.assertEqual(inspect(xs).status,"unavailable_ambiguous_boundary")

if __name__=="__main__":
    unittest.main()
