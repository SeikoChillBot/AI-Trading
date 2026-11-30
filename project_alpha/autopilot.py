"""Project Alpha: read-only market collection, frozen campaigns and paper risk controls."""
from __future__ import annotations
import argparse, hashlib, json, math, statistics, random, urllib.request, tempfile
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from project_alpha.engine import target, legacy

ASSETS={"BTC":"XBTUSD","ETH":"ETHUSD","SOL":"SOLUSD"}
COST=0.008
VERSION=1
DAYS=90
ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"project_alpha"/"data"
WEB=ROOT/"docs"/"alpha"

def now(): return datetime.now(timezone.utc)
def canonical(x): return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(x): return hashlib.sha256(canonical(x).encode()).hexdigest()
def read(path,default):
    return json.loads(path.read_text()) if path.exists() else default
def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False,encoding="utf-8") as f:
        f.write(json.dumps(obj,indent=2,allow_nan=False)+"\n"); name=f.name
    Path(name).replace(path)

def validate(bars):
    for i,r in enumerate(bars):
        d=date.fromisoformat(r[0])
        if d>=now().date() or not all(math.isfinite(x) and x>0 for x in r[1:]):
            raise ValueError("invalid daily price or incomplete day")
        if i and d-date.fromisoformat(bars[i-1][0])!=timedelta(days=1):
            raise ValueError("missing or duplicate daily bar")
    if len(bars)<600: raise ValueError("insufficient history")

def collect(old):
    result={}
    for asset,pair in ASSETS.items():
        req=urllib.request.Request("https://api.kraken.com/0/public/OHLC?interval=1440&pair="+pair,headers={"User-Agent":"SeikoAlpha/1"})
        with urllib.request.urlopen(req,timeout=25) as response:
            body=json.load(response)
        if body["error"]: raise ValueError("Kraken returned error")
        data=next(v for k,v in body["result"].items() if k!="last")
        bars=[[datetime.fromtimestamp(r[0],timezone.utc).date().isoformat(),float(r[1]),float(r[4])] for r in data if datetime.fromtimestamp(r[0],timezone.utc).date()<now().date()]
        merged={r[0]:r for r in old.get(asset,[])}
        for r in bars:
            if r[0] in merged and merged[r[0]]!=r: raise ValueError("historical bar revised; audit required")
            merged[r[0]]=r
        result[asset]=[merged[k] for k in sorted(merged)]
        validate(result[asset])
        if result[asset][-1][0]!=(now().date()-timedelta(days=1)).isoformat():
            raise ValueError("stale price feed")
    return result

def align(data):
    common=set.intersection(*(set(r[0] for r in bars) for bars in data.values()))
    days=sorted(common); maps={a:{r[0]:r[1:] for r in bars} for a,bars in data.items()}
    if len(days)<600 or any(date.fromisoformat(b)-date.fromisoformat(a)!=timedelta(days=1) for a,b in zip(days,days[1:])):
        raise ValueError("incomplete aligned dataset")
    return days,{a:[maps[a][d] for d in days] for a in ASSETS}

def replay(days,data,spec,start,end,cost=COST):
    """Signal on prior close, fill at next daily open. No artificial end liquidation."""
    cash=1.; pos={}; entry={}; closed=[]; paid=0.; peak=1.; dd=0.; stopped=False; curve=[1.]; rows=[]; orders=0
    assets=spec["assets"]; family=spec["family"]; n=spec["lookback"]
    if not 1<=start<=end<=len(days) or not 0<=cost<.2: raise ValueError("simulation bounds")
    for i in range(start,end):
        equity_open=cash+sum(q*data[a][i][0] for a,q in pos.items())
        if family not in ("cash","hold") and equity_open<=peak*.85: stopped=True
        if stopped: want=set()
        elif family=="cash": want=set()
        elif family=="hold": want=set(assets)
        elif i==start or (i-start)%7==0:
            scores=[]
            for a in assets:
                closes=[r[1] for r in data[a][:i]]
                if len(closes)<=n: continue
                if signal(closes,family,n,a in pos):
                    scores.append((closes[-1]/closes[-n-1]-1,a))
            want={a for _,a in sorted(scores,reverse=True)[:2]}
        else: want=set(pos)
        for a in sorted(set(pos)-want):
            gross=pos.pop(a)*data[a][i][0]; proceeds=gross*(1-cost)
            paid+=gross*cost; cash+=proceeds; closed.append(proceeds-entry.pop(a)); orders+=1
        additions=sorted(want-set(pos))
        for a in additions:
            # Equal risk budget capped at half total capital per position, no leverage.
            budget=min(cash,equity_open*.5 if len(assets)<=2 else equity_open/3)
            if budget<=1e-10: continue
            o=data[a][i][0]; q=budget/(o*(1+cost)); pos[a]=q; entry[a]=budget
            cash-=budget; paid+=q*o*cost; orders+=1
        equity=cash+sum(q*data[a][i][1]*(1-cost) for a,q in pos.items())
        peak=max(peak,equity); dd=max(dd,1-equity/peak)
        if family not in ("cash","hold") and dd>=.15: stopped=True
        curve.append(equity); rows.append([days[i],round(equity,8)])
    returns=[b/a-1 for a,b in zip(curve,curve[1:])]
    sd=statistics.stdev(returns) if len(returns)>1 else 0
    gains=sum(x for x in closed if x>0); losses=-sum(x for x in closed if x<0)
    return {"net":curve[-1]-1,"drawdown":dd,"cost":paid,"closed":len(closed),"orders":orders,"sharpe":statistics.mean(returns)/sd*math.sqrt(365) if sd else None,"profit_factor":gains/losses if losses else None,"stopped":stopped,"cash":cash,"curve":rows,"returns":returns}

def signal(closes,family,n,held):
    if family=="mean_reversion":
        # Only consider pullbacks within an established uptrend, not standalone oversold signals.
        if len(closes)<max(n+1,180): return False
        x=closes[-1]; avg=statistics.mean(closes[-n-1:-1])
        long=statistics.mean(closes[-180:])
        if held: return x<avg and x>long
        returns=[b/a-1 for a,b in zip(closes[-31:-1],closes[-30:])]
        return x<avg*.97 and x>long and statistics.stdev(returns)<.035
    return target(closes,"trend" if family=="rotation" else family,n,held)

def bench(spec,family):
    return {"family":family,"assets":spec["assets"],"lookback":spec["lookback"]}

def slim(m): return {k:v for k,v in m.items() if k not in ("returns","curve")}

def advisory(root):
    # A cached response is admissible only while its original model call is fresh.
    # No new API call; only compile bounded inspiration, never execute model text.
    try:
        p=read(root/"reports"/"ai_research_proposals.json",{})
        t=datetime.fromisoformat(p["model_last_called_at"].replace("Z","+00:00"))
        generated=datetime.fromisoformat(p["generated_at"].replace("Z","+00:00"))
        current=now()
        if (p.get("source")!="gemini_generate_content"
                or p.get("state")!="model_reflection_completed"
                or p.get("provider")!="gemini"
                or type(p.get("used_cache")) is not bool
                or not t<=generated<=current
                or not timedelta(0)<=current-t<=timedelta(hours=12)):
            raise ValueError("no fresh Gemini evidence")
        ideas=[]
        designs=p.get("strategy_designs",[])
        tasks=p.get("research_tasks",[])
        if not isinstance(designs,list) or not isinstance(tasks,list):
            raise ValueError("invalid proposal containers")
        candidates=designs[:2]+[x.get("strategy") for x in tasks[:2] if isinstance(x,dict)]
        for x in candidates:
            if not isinstance(x,dict): continue
            f={"trend_following":"trend","ema_trend":"trend","breakout":"breakout","mean_reversion":"mean_reversion"}.get(x.get("logic"))
            a={"BTCUSD":"BTC","ETHUSD":"ETH","SOLUSD":"SOL"}.get(x.get("asset"))
            n=x.get("lookback_days")
            if f and a and type(n) is int and n in (10,20,40):
                ideas.append({"family":f,"assets":[a],"lookback":n})
        ideas=list({digest(x):x for x in ideas}.values())[:3]
        return {"source":"gemini_inspiration_local_compilation" if ideas else "gemini_no_compatible_idea",
                "timestamp":p["model_last_called_at"],"report_timestamp":p["generated_at"],
                "used_cache":p["used_cache"],"ideas":ideas,
                "note":"Local rule compilation only; thresholds, exits and confirmations are not direct Gemini execution."}
    except (ValueError,KeyError,TypeError,OSError,AttributeError):
        return {"source":"quantitative_fallback","ideas":[]}

def grid(campaign,advice):
    windows=((30,60,120),(45,90,150),(25,75,135),(40,100,160))[campaign%4]
    specs=[{"family":f,"assets":[a],"lookback":n} for a in ASSETS for f in ("trend","momentum","breakout","mean_reversion") for n in windows]
    specs += [{"family":"rotation","assets":list(ASSETS),"lookback":n} for n in windows]
    return list({digest(x):x for x in specs+advice["ideas"]}.values())

def screen(days,data,campaign,advice,excluded=()):
    end=len(days); cut=int(end*.8); first=max(181,int(end*.4)); edges=[first+(cut-first)*i//4 for i in range(5)]
    ranked=[]
    for spec in grid(campaign,advice):
        if digest(spec) in excluded: continue
        folds=[replay(days,data,spec,a,b,COST*2) for a,b in zip(edges,edges[1:])]
        scores=[m["net"] for m in folds]
        rank=min(scores)
        ranked.append((rank,digest(spec),spec))
    ranked.sort(key=lambda r:(-r[0],r[1]))
    if not ranked: return {"tested":0,"candidate":None,"reason":"no_new_specs","historical_end":days[-1]}
    picked=ranked[0]
    result={"tested":len(ranked),"screen_score":picked[0],"candidate":None,"screen_end":days[cut-1],"historical_end":days[-1],"top":picked[2],"screen_scores":[{"spec":spec,"min_stress_net":score} for score,_,spec in ranked]}
    if picked[0]<=0: return dict(result,reason="no_positive_stress_in_every_fold")
    spec=picked[2]
    m=replay(days,data,spec,cut,end); stress=replay(days,data,spec,cut,end,COST*2); hold=replay(days,data,bench(spec,"hold"),cut,end)
    result["historical"]={"normal":slim(m),"stress":slim(stress),"hold":slim(hold)}
    if m["net"]>max(0,hold["net"]) and stress["net"]>0 and m["drawdown"]<.15 and m["closed"]>=3 and not m["stopped"]:
        result["candidate"]=spec; return dict(result,reason="frozen_for_future_only")
    return dict(result,reason="historical_gate_rejected")

def lower_bound(excess,attempts):
    # Circular moving-block bootstrap: conservative multiplicity adjustment; not proof of independence.
    n=len(excess)
    if n<90 or attempts<1: return None
    rng=random.Random(90210); means=[]; block=10
    for _ in range(4000):
        sample=[]
        while len(sample)<n:
            j=rng.randrange(n); sample.extend(excess[(j+k)%n] for k in range(block))
        means.append(statistics.mean(sample[:n]))
    means.sort(); q=.05/(2*attempts)
    if q*len(means)<1: return None
    return means[int(q*len(means))-1]

def assess(days,data,record,attempts):
    spec=record["screen"]["candidate"]; start_date=record["start"]
    if not spec: return {"status":"cash_research","observations":0}
    start=next((i for i,d in enumerate(days) if d>=start_date),len(days))
    if start==len(days): return {"status":"awaiting_new_days","observations":0}
    end=len(days) if record.get("ever_qualified") else min(len(days),start+DAYS)
    m=replay(days,data,spec,start,end); stress=replay(days,data,spec,start,end,COST*2); h=replay(days,data,bench(spec,"hold"),start,end)
    n=end-start; limits=[lower_bound([x-y for x,y in zip(m["returns"],h["returns"])],attempts),lower_bound(m["returns"],attempts)]
    checks={"days":n>=DAYS,"closed":m["closed"]>=5,"profit":m["net"]>max(0,h["net"]),"costs":stress["net"]>0,"risk":not m["stopped"] and m["drawdown"]<.15,"sharpe":(m["sharpe"] or 0)>1,"profit_factor":(m["profit_factor"] or 0)>1.5,"confidence":all(x is not None and x>0 for x in limits)}
    status="paper_qualified" if (all(checks.values()) if not record.get("ever_qualified") else checks["risk"] and checks["profit"] and checks["costs"]) else "observing" if n<DAYS and not m["stopped"] else "rejected"
    return {"status":status,"observations":n,"metrics":slim(m),"stress":slim(stress),"hold":slim(h),"checks":checks,"lower_excess":limits,"curve":m["curve"]}

def cycle(root=ROOT,store=STORE,web=WEB):
    state=read(store/"state.json",{"version":VERSION,"campaigns":[]})
    if state["version"]!=VERSION: raise ValueError("state version mismatch")
    old=read(store/"bars.json",{})
    data=collect(old); days,aligned=align(data); advice=advisory(root)
    knowledge=legacy(root)
    records=state["campaigns"]; today=now().date()
    current=records[-1] if records else None
    if current and not current.get("ever_revoked") and current["assessment"]["status"]!="rejected":
        assessment=assess(days,aligned,current,sum(bool(r["screen"]["candidate"]) for r in records))
        current["assessment"]=assessment
    if current and current.get("ever_qualified") and current["assessment"]["status"]!="paper_qualified":
        current["ever_revoked"]=True; current["assessment"]["status"]="revoked"
    # Empty research campaigns may advance weekly; frozen candidates are never refit mid-test.
    if not current or (today-date.fromisoformat(current["start"])).days>=(DAYS if current["screen"]["candidate"] else 7) and current["assessment"]["status"]!="paper_qualified":
        excluded={digest(r["screen"]["candidate"]) for r in records if r["screen"]["candidate"]}
        result=screen(days,aligned,len(records),advice,excluded)
        current={"id":len(records)+1,"frozen_at":now().isoformat(),"start":(today+timedelta(days=1)).isoformat(),"history_hash":digest(data),"code_version":VERSION,"screen":result,"advice":advice,"assessment":{"status":"awaiting_new_days" if result["candidate"] else "cash_research","observations":0}}
        records.append(current)
    # Qualified strategies are still only paper. Reassess daily; a revoked candidate is not silently reinstated.
    if current.get("ever_revoked"): current["assessment"]["status"]="revoked"
    if current["assessment"]["status"]=="paper_qualified": current["ever_qualified"]=True
    report={"version":VERSION,"updated":now().isoformat(),"last_bar":days[-1],"mode":"paper_only","real_orders":False,"capital_real":0,"paper_budget_usd":1000,"data_source":"Kraken closed UTC daily OHLC","legacy":knowledge,"advice":advice["source"],"status":current["assessment"]["status"],"current":current,"campaigns":[{"id":r["id"],"start":r["start"],"status":r["assessment"]["status"],"tested":r["screen"]["tested"]} for r in records]}
    write(store/"bars.json",data); write(store/"state.json",state); write(web/"status.json",report)
    return report

def main():
    try: cycle()
    except Exception as e:
        # Keep the last valid metrics and mark stale. Do not generate fictional prices or fills.
        p=WEB/"status.json"; r=read(p,{"mode":"paper_only","real_orders":False,"capital_real":0})
        r.update(status="data_unavailable",last_attempt=now().isoformat(),error_class=type(e).__name__)
        write(p,r)
        raise
if __name__=="__main__": main()
