"""Read-only evidence ranking for the independent V3 research campaign."""
import json
import math
from pathlib import Path

def rank(trials):
    result=[]
    for t in trials:
        n=t.get("net_pct")
        h=t.get("hold_net_pct")
        d=t.get("max_drawdown_pct")
        trades=t.get("closed_trades",0)
        if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (n,h,d,trades)) or trades<1:
            continue
        result.append({"id":t["id"],"asset":t["asset"],"logic":t["logic"],
                       "net_pct":n,"hold_pct":h,"drawdown_pct":d,"closed_trades":trades,
                       "score":(min(n,n-h)-0.5*d)*min(1,trades/20),
                       "status":"research_only","validated":False})
    return sorted(result,key=lambda r:(-r["score"],r["id"]))

def main():
    root=Path(__file__).resolve().parents[1]
    source=json.loads((root/"reports/strategy_forward.json").read_text())
    output={"schema":1,"paper_only":True,"source_generated_at":source["generated_at"],
            "candidates":rank(source["trials"]),"validated_robots":0}
    target=root/"seiko_v3/evidence.json"
    target.write_text(json.dumps(output,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    main()
