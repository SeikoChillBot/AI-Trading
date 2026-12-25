"""Private OHLC research only, no network/production engine. Run on a folder of three Kraken JSON responses, discard current candle. No raw data to publish."""
import json, statistics, datetime as dt
from pathlib import Path
STEP=1800; N=336; LIMIT=4; EXPOSURE=.35

def load(p):
    obj=json.loads(p.read_text()); rows=next(v for k,v in obj['result'].items() if k!='last')[:-1]
    b=[(int(r[0]),float(r[1]),float(r[4]),float(r[5])*float(r[6])) for r in rows]
    assert len(b)==720 and all(t%STEP==0 and o>0 and c>0 and v>=0 for t,o,c,v in b)
    assert all(x[0]<y[0] for x,y in zip(b,b[1:]))
    return b

def signals(b):
    prev=False; out=[]
    for i in range(N,len(b)):
        t,o,c,v=b[i]
        if t-b[i-N][0]!=N*STEP: prev=False; continue
        baseline=statistics.median(r[3] for r in b[i-N:i])
        ratio=v/baseline if baseline>0 else 0
        high=ratio>=LIMIT
        if high and not prev: out.append((i,ratio,c/o-1))
        prev=high
    return out

def run(b,events,kind,h,fee):
    cash=100.; peak=cash; dd=0; last_exit=-1; outcomes=[]; blocked=0; fees=0; missing=0
    for i,ratio,ret in events:
        if not (ret>0 if kind=='momentum' else ret<0): continue
        e=i+2;x=e+h
        if e<last_exit:blocked+=1;continue
        if x>=len(b) or b[x][0]-b[i][0]!=(x-i)*STEP:missing+=1;continue
        invested=cash*EXPOSURE; p=b[e][1]; q=invested/(p*(1+fee)); cost=q*p*fee
        proceeds=q*b[x][1]*(1-fee); fees+=cost+q*b[x][1]*fee
        pnl=proceeds-invested; cash+=pnl; outcomes.append(pnl); last_exit=x
        peak=max(peak,cash);dd=max(dd,(peak-cash)/peak)
    return dict(strategy=kind,holding_hours=h/2,fee_side_pct=fee*100,n=len(outcomes),wins=sum(x>0 for x in outcomes),net_pct=round(cash-100,4),closed_dd_pct=round(dd*100,4),fees=round(fees,4),overlap_skipped=blocked,unavailable_exit=missing)

def iso(t):return dt.datetime.fromtimestamp(t,dt.timezone.utc).isoformat()
def experiment(folder):
    results={}
    for pair in ('XBTUSD','ETHUSD','SOLUSD'):
        b=load(Path(folder)/(pair+'.json'));events=signals(b)
        stats=[run(b,events,k,h,f) for k in ('momentum','contrarian') for h in (2,8) for f in (.009,.018)]
        results[pair]=dict(first=iso(b[0][0]),last=iso(b[-1][0]),eligible_from=iso(b[N][0]),bars=len(b),gaps=sum(y[0]-x[0]!=STEP for x,y in zip(b,b[1:])),clusters=len(events),positive=sum(r>0 for _,_,r in events),negative=sum(r<0 for _,_,r in events),results=stats)
        if pair=='XBTUSD':
            target=int(dt.datetime(2026,12,25,9,30,tzinfo=dt.timezone.utc).timestamp());idx=next((i for i,r in enumerate(b) if r[0]==target),None)
            if idx is not None and idx>=N:
                i=idx;o,c,v=b[i][1:];m=statistics.median(r[3] for r in b[i-N:i]);entry=i+2
                event=dict(time=iso(target),ratio=round(v/m,3),event_return_pct=round((c/o-1)*100,3),entry_time=iso(b[entry][0]) if entry<len(b) else None,first_in_cluster=any(k==i for k,_,_ in events))
                for h in (2,8):
                    exit=entry+h
                    if exit<len(b) and b[exit][0]-target==(exit-i)*STEP: event[f'after_{h/2:g}h_pct']=round((b[exit][1]/b[entry][1]-1)*100,4);event[f'after_{h/2:g}h_net_pct']=round(((b[exit][1]/b[entry][1])*(1-.009)/(1+.009)-1)*100,4)
                    else:event[f'after_{h/2:g}h_pct']=None
                results[pair]['observed_morning_event']=event
    return results
if __name__=='__main__':
    import sys
    print(json.dumps(experiment(sys.argv[1]),indent=2))
