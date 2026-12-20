"use strict";

const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const test=require("node:test");
const vm=require("node:vm");
const code=fs.readFileSync(path.join(__dirname,"../docs/v3/lab.js"),"utf8");
const init=code.indexOf("(async () => {\n  try {\n    const response=await fetch");
assert.notEqual(init,-1);
const labActivity=vm.runInNewContext(code.slice(0,init)+"\nlabActivity",{
  window:{addEventListener(){}},location:{hash:"#main"}
});
const now=Date.parse("2026-12-20T05:42:00Z");
function status(){
  return {
    paper_only:true,real_orders:false,as_of:"2026-12-19",generated_at:"2026-12-20T05:11:27.735Z",
    health:{state:"collected",last_bar:"2026-12-19"},
    science:{state:"no_new_compatible_hypotheses",used_cache:true,model_called_at:"2026-12-20T01:57:28Z"},
    robots:[0,1].map(filled_orders=>({status:"observing",latest:{results:{strategy:{
      paper_only:true,real_orders:false,start:"2026-12-12",end:"2026-12-19",filled_orders
    }}}}))
  };
}
function flux(){
  const asset={volume:{status:"observed"},prints:{status:"observed",coverage_to:"2026-12-20T05:30:00Z"}};
  return {schema:1,source:"Kraken Spot",scope:"market_observation_only",window_start:"2026-12-20T05:00:00Z",
    window_end:"2026-12-20T05:30:00Z",collection_mode:"dot_fallback",
    assets:Object.fromEntries(["BTC","ETH","SOL"].map(s=>[s,structuredClone(asset)]))};
}
const summary=(s,f,t=now)=>Object.fromEntries(labActivity(s,f,t));

test("reports the bar and publication timestamps separately, and labels cached research",()=>{
  const text=summary(status(),flux());
  assert.match(text["Bougies journalières"],/2026-12-19 \(UTC\)/);
  assert.match(text["Rapport V3 publié"],/20 déc\. 2026.*05:11 UTC/);
  assert.match(text["Recherche"],/Aucune nouvelle.*cache.*01:57 UTC/);
  assert.match(text["Simulation V3"],/2 sur 2.*1 exécution fictive cumulée.*pas un compteur du jour/);
  assert.match(text["Flux Kraken (observation, par créneau de 30 min)"],/05:30 UTC.*complète.*collecte de secours/);
});
test("distinguishes known zero from missing or inconsistent fills",()=>{
  const s=status();
  s.robots[1].latest.results.strategy.filled_orders=0;
  assert.match(summary(s,{} )["Simulation V3"],/0 exécutions/);
  for (const invalid of [undefined,null,"0",-1,0.5]) {
    s.robots[1].latest.results.strategy.filled_orders=invalid;
    assert.match(summary(s,{})["Simulation V3"],/Cumul.*non confirmé/);
  }
  s.robots[1].latest.results.strategy.filled_orders=0;
  s.robots[1].latest.results.strategy.end="2026-12-18";
  assert.match(summary(s,{})["Simulation V3"],/Cumul.*non confirmé/);
});
test("marks pending or broken daily collection without conflating the recent report time",()=>{
  const s=status();
  s.health.last_bar="2026-12-18";
  assert.match(summary(s,{})["Bougies journalières"],/En attente/);
  s.health.state="stale";
  assert.match(summary(s,{})["Bougies journalières"],/défaut/);
  s.health.last_bar="2026-02-31";
  assert.match(summary(s,{})["Bougies journalières"],/Non renseignée/);
});
test("handles incomplete, unavailable, old and untrusted Kraken windows",()=>{
  const f=flux(),key="Flux Kraken (observation, par créneau de 30 min)";
  f.assets.SOL.prints.coverage_to="2026-12-20T05:20:00Z";
  assert.match(summary(status(),f)[key],/partielle/);
  f.assets={};
  assert.match(summary(status(),f,now+3600000)[key],/non confirmée.*ancien/);
  f.source="unknown";
  assert.match(summary(status(),f)[key],/non renseigné/);
  assert.match(summary(status(),{})[key],/non renseigné/);
});

test("never substitutes a bar date, invalid date, or future time for report publication",()=>{
  const s=status();
  for (const invalid of [undefined,null,"2026-12-19","bad","2026-12-21T05:11:27Z"]) {
    s.generated_at=invalid;
    assert.equal(summary(s,{})["Rapport V3 publié"],"Non renseignée");
  }
  assert.match(code,/\$\("updated"\)\.textContent=publishedTime\(data\.generated_at\)/);
});

test("a report load failure removes the loading placeholder and invalidates the hero",()=>{
  const nodes={"updated":{textContent:"old time"},"notice":{hidden:true},
    "lab-activity":{replaceChildren(node){this.child=node;}}};
  const context={
    window:{addEventListener(){}},location:{hash:"#main"},
    document:{getElementById(id){return nodes[id];},createElement(){return {};}},
  };
  const handlers=vm.runInNewContext(code.slice(0,init)+"\n({applyLoadFailure,reportRequestOptions})",context);
  handlers.applyLoadFailure({name:"TimeoutError",message:"raw timeout detail"});
  assert.equal(nodes.updated.textContent,"Non renseignée");
  assert.match(nodes["lab-activity"].child.textContent,/État du labo indisponible/);
  assert.equal(nodes.notice.hidden,false);
  assert.match(nodes.notice.textContent,/délai prévu/);
  assert.equal(handlers.reportRequestOptions().signal,undefined);
  context.AbortSignal={timeout(ms){return {ms}}};
  assert.equal(handlers.reportRequestOptions().signal.ms,9000);
});
