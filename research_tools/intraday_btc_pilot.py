"""Predeclared paper-only diagnostic, not V3 engine or selection. No network."""
from decimal import Decimal as D, ROUND_DOWN
from pathlib import Path
from datetime import datetime,timezone,timedelta
from collections import defaultdict,deque
import csv,json,hashlib
P=Path(__file__).parent
LOT=D('0.00000001');MINQ=D('0.00006');MINC=D('.5');ALLOC=D('.35')
def load(q,data_dir=P):
 p=Path(data_dir)/f'btc_q{q}.csv'; rows={}
 with p.open() as f:
  for x in csv.reader(f):
   assert len(x)==7
   t=int(x[0]);assert t%900==0 and t not in rows
   o,h,l,c,v=map(D,x[1:6]);assert h>=max(o,c)>=min(o,c)>=l>0 and v>=0 and int(x[6])>=0
   rows[t]=(o,h,l,c)
 lo=int(datetime(2026,1 if q==1 else 4,1,tzinfo=timezone.utc).timestamp());hi=int(datetime(2026,4 if q==1 else 7,1,tzinfo=timezone.utc).timestamp())
 assert all(lo<=t<hi for t in rows)
 bars=[];missing=[]
 for t in range(lo,hi,1800):
  if t not in rows or t+900 not in rows:missing.append(t);continue
  bars.append((t,rows[t][0],rows[t+900][3]))
 assert len(bars)+len(missing)==(hi-lo)//1800
 return lo,hi,bars,missing,hashlib.sha256(p.read_bytes()).hexdigest()
def qty_for(budget,price,fee):return (budget/(price*(1+fee))).quantize(LOT,rounding=ROUND_DOWN)
def pct(a,b):return float((a/b-1)*100)
def periods(values,start,end):
 # values record observed bar CLOSE equity indexed actual UTC boundary, with initial opening equity.
 d=datetime.fromtimestamp(start,timezone.utc);a=d.replace(hour=0,minute=0,second=0,microsecond=0)
 a+=timedelta(days=(7-a.weekday())%7)
 if a.timestamp()<start:a+=timedelta(days=7)
 w=[]
 while (a+timedelta(days=7)).timestamp()<=end:
  b=a+timedelta(days=7);x=values.get(int(a.timestamp()));y=values.get(int(b.timestamp()))
  if x is not None and y is not None:w.append(pct(y,x))
  a=b
 a=d.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
 def nxt(a):return a.replace(year=a.year+(a.month==12),month=a.month%12+1)
 if a.timestamp()<start:a=nxt(a)
 m=[]
 while nxt(a).timestamp()<=end:
  b=nxt(a);x=values.get(int(a.timestamp()));y=values.get(int(b.timestamp()))
  if x is not None and y is not None:m.append(pct(y,x))
  a=b
 return {'weeks':len(w),'weeks_positive':sum(x>0 for x in w),'months':len(m),'months_positive':sum(x>0 for x in m),'weekly_pct':w,'monthly_pct':m}
def run(bars,start,end,budget,fee,cadence):
 cash=budget;qty=D(0);entry=None;pending=None;stopped=False;fees=D(0);peak=budget;dd=D(0);closed=orders=blocked=0;last=None;history=deque(maxlen=49);trace={};holdqty=holdcash=None;first=None;final=None;skip_gap=0
 for t,o,c in bars:
  if last is not None and t!=last+1800:
   history.clear()
   if pending:skip_gap+=1;pending=None
  last=t
  if first is None and len(history)>=48:
   first=t;trace[t]=budget;holdqty=qty_for(budget,o,fee);holdcash=budget-holdqty*o*(1+fee)
   if holdqty<MINQ or holdqty*o<MINC:holdqty=None
  if first is not None and pending:
   act=pending;pending=None
   if act=='buy' and not stopped and not qty:
    q=qty_for(cash*ALLOC,o,fee)
    if q<MINQ or q*o<MINC:blocked+=1
    else:qty=q;entry=t;notional=q*o;f=notional*fee;cash-=notional+f;assert cash>=0;fees+=f;orders+=1
   elif act=='sell' and qty:
    notional=qty*o;f=notional*fee
    if qty>=MINQ and notional>=MINC:cash+=notional-f;fees+=f;orders+=1;closed+=1;qty=D(0);entry=None
  history.append(c)
  if first is None:continue
  equity=cash+qty*c;peak=max(peak,equity);dd=max(dd,(peak-equity)/peak);trace[t+1800]=equity;final=equity
  if (peak-equity)/peak>=D('.10'):stopped=True
  if stopped:
   if qty:pending='sell'
   continue
  if cadence==48 and (t+1800)%86400!=0:continue
  if len(history)!=49:continue
  ret=history[-1]/history[0]-1
  if qty and (ret<=0 or t+1800-entry>=72*3600):pending='sell'
  if not qty and ret>=D('.04'):pending='buy'
 assert first is not None and final is not None
 return {'budget':int(budget),'fee':str(fee),'cadence':'30m' if cadence==1 else '1d','start':datetime.fromtimestamp(first,timezone.utc).isoformat(),'end':datetime.fromtimestamp(end,timezone.utc).isoformat(),'net_pct':pct(final,budget),'fees':float(fees),'max_dd_pct':float(dd*100),'closed':closed,'orders':orders,'blocked':blocked,'open_position':bool(qty),'stopped':stopped,'skip_gap_pending':skip_gap,'hold_pct':None if holdqty is None else pct(holdcash+holdqty*bars[-1][2],budget),'cash_pct':0,**periods(trace,first,end)}
def experiment(data_dir):
 out=[];coverage=[]
 for q in (1,2):
  lo,hi,bars,missing,sha=load(q,data_dir);coverage.append({'quarter':q,'bars':len(bars),'missing':len(missing),'sha256':sha})
  for budget in (D(20),D(50),D(100)):
   for fee in (D('.009'),D('.018')):
    for cadence in (1,48):out.append({'quarter':q,**run(bars,lo,hi,budget,fee,cadence)})
 return {'paper_only':True,'real_orders':False,'coverage':coverage,'results':out}

if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('data_directory',type=Path);args=parser.parse_args()
 print(json.dumps(experiment(args.data_directory),indent=2))
