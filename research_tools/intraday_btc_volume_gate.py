"""Private TRAIN comparison: BTC 24h momentum with or without a causal volume gate.
Paper-only diagnostic, no network, no production engine change."""
from collections import deque
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D, ROUND_DOWN
from pathlib import Path
from statistics import median
import csv, hashlib, json
STEP=1800; LOOKBACK=336; LOT=D('0.00000001'); MINQ=D('0.00006'); MINC=D('.5')
def load(path, q):
    lo=int(datetime(2026,1 if q==1 else 4,1,tzinfo=timezone.utc).timestamp())
    hi=int(datetime(2026,4 if q==1 else 7,1,tzinfo=timezone.utc).timestamp())
    rows={}
    with open(path) as f:
        for x in csv.reader(f):
            assert len(x)==7
            t=int(x[0]); o,h,l,c,v=map(D,x[1:6])
            assert t%900==0 and lo<=t<hi and t not in rows
            assert h>=max(o,c)>=min(o,c)>=l>0 and v>=0 and int(x[6])>=0
            rows[t]=(o,c,v)
    bars=[]; missing=[]
    for t in range(lo,hi,STEP):
        if t not in rows or t+900 not in rows: missing.append(t); continue
        bars.append((t,rows[t][0],rows[t+900][1],rows[t][2]+rows[t+900][2]))
    return bars,lo,hi,missing,hashlib.sha256(Path(path).read_bytes()).hexdigest()
def pct(a,b): return float((a/b-1)*100)
def qty_for(budget,price,fee): return (budget/(price*(1+fee))).quantize(LOT,rounding=ROUND_DOWN)
def feature(history,v,c):
    if len(history)!=LOOKBACK: return None
    base=median([x[1] for x in history]); ret=c/history[-48][0]-1
    return ret, (v>=2*base if base>0 else False)
def periods(trace,start,end,missing):
    def stats(ranges):
        clean=[]
        for a,b in ranges:
            a=int(a.timestamp()); b=int(b.timestamp())
            if a<start or b>end or any(a<=t<b for t in missing): continue
            if a in trace and b in trace: clean.append(pct(trace[b],trace[a]))
        return len(clean),sum(x>0 for x in clean)
    d=datetime.fromtimestamp(start,timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    w=d+timedelta(days=(7-d.weekday())%7)
    wr=[]
    while w.timestamp()<end: wr.append((w,w+timedelta(days=7))); w+=timedelta(days=7)
    m=d.replace(day=1); mr=[]
    while m.timestamp()<end:
        nxt=m.replace(year=m.year+(m.month==12),month=m.month%12+1)
        mr.append((m,nxt));m=nxt
    n,np=stats(wr); k,kp=stats(mr)
    return dict(weeks=n,weeks_positive=np,months=k,months_positive=kp)
def run(bars,end,missing,budget,fee,gated):
    cash=budget; qty=D(0); entry=None; pending=None
    stopped=False; fee_paid=D(0); peak=budget; dd=D(0)
    closed=orders=blocked=0; last=None; hist=deque(maxlen=LOOKBACK)
    trace={}; holdqty=holdcash=None; first=None; final=None
    gaps=eligible=signals=passed=0
    def mark(o):
        nonlocal peak,dd,stopped
        value=cash+qty*o;peak=max(peak,value);dd=max(dd,(peak-value)/peak)
        if (peak-value)/peak>=D('.1'): stopped=True
        return value
    for t,o,c,v in bars:
        if last is not None and t!=last+STEP:
            hist.clear()
            if pending: gaps+=1;pending=None
        last=t
        f=feature(hist,v,c)
        if first is None and f is not None:
            first=t;trace[t]=budget;holdqty=qty_for(budget,o,fee);holdcash=budget-holdqty*o*(1+fee)
            if holdqty<MINQ or holdqty*o<MINC:holdqty=None
        if first is not None:
            mark(o)
            if pending and pending=='sell' and qty:
                notional=qty*o
                if qty>=MINQ and notional>=MINC:
                    cost=notional*fee;cash+=notional-cost;fee_paid+=cost;qty=D(0);entry=None;closed+=1;orders+=1
                else:blocked+=1
            elif pending=='buy' and not stopped and not qty:
                q=qty_for(cash*D('.35'),o,fee)
                if q<MINQ or q*o<MINC: blocked+=1
                else:
                    notional=q*o;cost=notional*fee;cash-=notional+cost;assert cash>=0
                    qty=q;entry=t;fee_paid+=cost;orders+=1
            pending=None
            final=mark(c);trace[t+STEP]=final
            if f is not None:
                ret,gate=f;eligible+=1
                if ret>=D('.04'):signals+=1;passed+=int(gate)
            # Exit rules remain active during a volume warmup after gaps:
            # use 48 previous consecutive closes where available, no interpolation.
            ret=c/hist[-48][0]-1 if len(hist)>=48 else None
            if qty and (stopped or (ret is not None and ret<=0) or t+STEP-entry>=72*3600):pending='sell'
            elif not qty and not stopped and f is not None and f[0]>=D('.04') and (not gated or f[1]):pending='buy'
        hist.append((c,v))
    assert first is not None and final is not None
    return dict(gated=gated,budget=int(budget),fee=str(fee),start=datetime.fromtimestamp(first,timezone.utc).isoformat(),
       end=datetime.fromtimestamp(end,timezone.utc).isoformat(),net_pct=pct(final,budget),
       fees=float(fee_paid),max_dd_pct=float(dd*100),closed=closed,orders=orders,
       blocked_orders=blocked,open_position=bool(qty),stopped=stopped,cancelled_on_gap=gaps,
       eligible=eligible,momentum_signals=signals,confirmed_signals=passed,
       hold_pct=None if holdqty is None else pct(holdcash+holdqty*bars[-1][2],budget),cash_pct=0,
       **periods(trace,first,end,missing))
def experiment(folder):
    results=[];coverage=[]
    for q in (1,2):
        bars,lo,hi,missing,sha=load(Path(folder)/f'Q{q}.csv',q)
        coverage.append(dict(quarter=q,num_bars=len(bars),missing=len(missing),sha256=sha))
        for budget in (D(20),D(50),D(100)):
            for fee in (D('.009'),D('.018')):
                for gated in (False,True):results.append(dict(quarter=q,**run(bars,hi,missing,budget,fee,gated)))
    return dict(paper_only=True,real_orders=False,coverage=coverage,results=results)
if __name__=='__main__':
    import sys
    print(json.dumps(experiment(sys.argv[1]),indent=2))
