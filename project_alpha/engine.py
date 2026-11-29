"""Independent paper-only research; daily UTC crypto CSV timestamp,open,close."""
import argparse, csv, hashlib, json, math, statistics as st
from datetime import datetime, timedelta, timezone
from pathlib import Path

def load(path):
    rows=[]
    with open(path,newline="",encoding="utf-8") as f:
        for r in csv.DictReader(f):
            t=datetime.fromisoformat(r["timestamp"].replace("Z","+00:00"))
            o,c=float(r["open"]),float(r["close"])
            if t.tzinfo is None or t.utcoffset()!=timedelta(0) or t.time()!=datetime.min.time():
                raise ValueError("UTC midnight required")
            if rows and t-rows[-1][0]!=timedelta(days=1):
                raise ValueError("Missing or duplicate day")
            if t+timedelta(days=1)>datetime.now(timezone.utc) or not all(math.isfinite(x) and x>0 for x in (o,c)):
                raise ValueError("Invalid or unclosed bar")
            rows.append((t,o,c))
    if len(rows)<730: raise ValueError("Need 730 daily bars")
    return rows

def target(closes,family,n,held):
    if family=="cash": return False
    if family=="hold": return True
    if len(closes)<n+1: return False
    x=closes[-1]; w=closes[-n-1:-1]; m=st.mean(w)
    if family=="trend": return x>m*(.99 if held else 1.01)
    if family=="momentum": return x>w[0]*(.98 if held else 1.03)
    if family=="breakout": return x>st.mean(w) if held else x>max(w)*1.01
    raise ValueError("unknown family")

def simulate(rows,start,end,family,n,cost_bps=80,allocation=.5):
    if not 0<=cost_bps<10000 or not 0<allocation<=1 or not 1<=start<end<=len(rows):
        raise ValueError("Bad simulation parameters")
    cash,units=1.,0.; cost=cost_bps/10000; peak=1.; dd=0.; trades=0; paid=0.; curve=[1.]; pnl=[]; entry=0.
    closes=[r[2] for r in rows[:start]]
    for i in range(start,end):
        _,o,c=rows[i]
        want=target(closes,family,n,units>0)
        if want and not units:
            entry=cash*allocation; units=entry/(o*(1+cost)); cash-=entry; paid+=units*o*cost
        elif not want and units:
            proceeds=units*o*(1-cost); paid+=units*o*cost; cash+=proceeds; pnl.append(proceeds-entry); units=0.; trades+=1
        equity=cash+units*c*(1-cost)
        if i==end-1 and units:
            proceeds=units*c*(1-cost); paid+=units*c*cost; cash+=proceeds; pnl.append(proceeds-entry); units=0.; trades+=1; equity=cash
        peak=max(peak,equity); dd=max(dd,1-equity/peak); curve.append(equity); closes.append(c)
    returns=[b/a-1 for a,b in zip(curve,curve[1:])]
    sd=st.stdev(returns) if len(returns)>1 else 0
    gains=sum(x for x in pnl if x>0); losses=-sum(x for x in pnl if x<0)
    return dict(net=curve[-1]-1,drawdown=dd,roundtrips=trades,cost=paid,sharpe=st.mean(returns)/sd*math.sqrt(365) if sd else None,profit_factor=gains/losses if losses else None)

def legacy(root):
    root=Path(root); p=root/"reports/scientific_memory.json"; q=root/"state/strategy_knowledge_base.json"
    a=json.loads(p.read_text()); b=json.loads(q.read_text())
    if a.get("real_orders") is not False or b.get("real_orders") is not False: raise ValueError("Unexpected legacy scope")
    return {"hypotheses":a["recorded_hypotheses"],"failure_patterns":a["failure_patterns"],"tested_families":a["tested_logic_families"],"idea_count":len(b["ideas"]),"source_hashes":{str(x.relative_to(root)):hashlib.sha256(x.read_bytes()).hexdigest() for x in (p,q)},"policy":"Historical evidence informs cost stress and low-turnover grid; never counts as independent validation."}

def research(rows, costs):
    # Fixed grid; chronological screening only. Final segment scored for one frozen winner.
    grid=[(f,n) for f in ("trend","momentum","breakout") for n in (20,60,120)]
    cut=int(len(rows)*.75); first=int(len(rows)*.35); edges=[first+(cut-first)*i//4 for i in range(5)]
    ranked=[]
    for f,n in grid:
        folds=[simulate(rows,a,b,f,n,costs*2) for a,b in zip(edges,edges[1:])]
        score=min(x["net"] for x in folds)
        ranked.append({"family":f,"lookback":n,"screen_score":score,"folds":folds})
    ranked.sort(key=lambda x:x["screen_score"],reverse=True)
    winner=ranked[0]
    base={"screened":ranked,"screen_end":rows[cut-1][0].isoformat(),"holdout_start":rows[cut][0].isoformat(),"real_orders":False,"promotion":False}
    if winner["screen_score"]<=0:
        return dict(base,status="rejected_screen",selected=None,holdout=None)
    f,n=winner["family"],winner["lookback"]
    normal=simulate(rows,cut,len(rows),f,n,costs)
    stress=simulate(rows,cut,len(rows),f,n,costs*2)
    hold=simulate(rows,cut,len(rows),"hold",1,costs)
    reasons=[]
    if normal["net"]<=max(0,hold["net"]): reasons.append("cash_or_hold")
    if stress["net"]<=0: reasons.append("cost_stress")
    if normal["drawdown"]>.15: reasons.append("drawdown")
    if normal["roundtrips"]<20: reasons.append("sample")
    if (normal["sharpe"] or 0)<=1: reasons.append("sharpe")
    if normal["profit_factor"] is None or normal["profit_factor"]<=1.5: reasons.append("profit_factor_unproven")
    return dict(base,status="rejected_holdout" if reasons else "exploratory_candidate_only",selected={"family":f,"lookback":n},holdout={"normal":normal,"stress":stress,"hold":hold,"cash":0,"reasons":reasons})

def main():
    p=argparse.ArgumentParser(); p.add_argument("csv",type=Path); p.add_argument("--legacy-root",type=Path,default=Path(".")); p.add_argument("--cost-bps",type=float,default=80); p.add_argument("--output",type=Path,required=True); p.add_argument("--source",required=True); a=p.parse_args()
    if not 0<a.cost_bps<5000: p.error("cost-bps must be >0 and <5000")
    if a.output.exists(): p.error("Use a new report path; never overwrite evidence")
    rows=load(a.csv); knowledge=legacy(a.legacy_root)
    report=research(rows,a.cost_bps)
    report.update(source=a.source,data_sha256=hashlib.sha256(a.csv.read_bytes()).hexdigest(),legacy=knowledge,cost_bps_per_side=a.cost_bps,evidence="exploratory_historical_not_blind_or_prospective")
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open("x") as f: json.dump(report,f,indent=2,allow_nan=False)
if __name__=="__main__": main()
