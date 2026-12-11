"""Build the isolated V3 dashboard without modifying legacy reports."""
import json
from pathlib import Path
from seiko_v3.evidence import rank

def build(root):
    source=json.loads((root/"reports/strategy_forward.json").read_text())
    report={"schema":1,"paper_only":True,"source_generated_at":source["generated_at"],
            "candidates":rank(source["trials"]),"validated_robots":0}
    target=root/"docs/v3/evidence.json"
    target.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    return target

if __name__=="__main__":
    build(Path(__file__).resolve().parents[1])
