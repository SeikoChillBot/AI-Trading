"use strict";

const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const test=require("node:test");
const vm=require("node:vm");
const code=fs.readFileSync(path.join(__dirname,"../docs/v3/lab.js"),"utf8");
const init=code.indexOf("(async () => {",code.indexOf("function applyLoadFailure("));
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


const homeBrief=vm.runInNewContext(code.slice(0,init)+"\nhomeBrief",{
  window:{addEventListener(){}},location:{hash:"#main"}
});
const paper={paper_only:true,real_orders:false};
function homeStatus(){
  const s=status();
  s.science={...s.science,...paper};
  [0.2,0,-0.3].forEach((net_pct,i)=>{
    if(!s.robots[i])s.robots[i]={status:"observing"};
    s.robots[i].history=[{as_of:s.as_of,net_pct}];
  });
  return s;
}
const card=(brief,title)=>brief.cards.find(x=>x[0]===title)[1];

test("plain-language home separates performance from validation and handles stale or missing results",()=>{
  const s=homeStatus();
  const b=homeBrief(s,flux(),{},{...paper,status:"source_not_configured"},now);
  assert.match(b.headline,/Aucun robot/);
  assert.match(b.context,/3 stratégies crypto.*1 en hausse, 1 à l’équilibre, 1 en baisse/);
  assert.match(b.next,/frais doublés/);
  assert.match(card(b,"Bourse"),/n’ont pas démarré/);
  assert.match(card(b,"Recherche"),/sans nouvelle réponse/);
  s.robots[0].status="paper_validated";
  assert.match(homeBrief(s,{},{},{},now).headline,/1 sur 3.*en simulation, pas en réel/);
  s.robots[0].history[0].net_pct=null;
  assert.doesNotMatch(homeBrief(s,{},{},{},now).context,/hausse/);
  s.health.state="stale";
  assert.match(homeBrief(s,{},{},{},now).context,/pas confirmé à jour/);
  s.real_orders=true;
  assert.match(homeBrief(s,{},{},{},now).headline,/non confirmés/);
});

test("plain-language flux distinguishes unavailable, partial, complete and stale windows",()=>{
  const f=flux(), t=(x,n=now)=>card(homeBrief(homeStatus(),x,{},{},n),"Gros échanges crypto");
  assert.match(t(f),/Relevé complet/);
  f.assets.SOL.prints.status="partial";
  assert.match(t(f),/Relevé incomplet/);
  assert.match(t(f,now+3600000),/ancien/);
  f.scope="other";
  assert.match(t(f),/non disponible/);
});

test("small-capital summary requires a complete published week, all days and all stakes",()=>{
  const day=86400000,t=Date.parse("2026-12-21T04:00:00Z");
  const amounts=["20","50","100","1000"];
  const record={end:"2026-12-20",returns:Object.fromEntries(amounts.map((key,i)=>[key,{net:i===0?null:0}]))};
  const ledger={...paper,as_of:"2026-12-20",robots:[{weeks:[structuredClone(record)]},{weeks:[structuredClone(record)]}],
    observations:Array.from({length:8},(_,i)=>({day:new Date(Date.parse(record.end)-i*day).toISOString().slice(0,10)}))};
  const summary=()=>card(homeBrief(homeStatus(),{},ledger,{},t),"Petits budgets");
  assert.match(summary(),/Dernière semaine complète publiée.*20 décembre/);
  assert.doesNotMatch(summary(),/Aucun nouvel ordre/);
  for(const robot of ledger.robots) for(const key of amounts) robot.weeks[0].returns[key].orders=0;
  assert.match(summary(),/Aucun nouvel ordre simulé cette semaine/);
  ledger.robots[1].weeks[0].returns["20"].orders=null;
  assert.doesNotMatch(summary(),/Aucun nouvel ordre/);
  ledger.robots[1].weeks[0].returns["20"].orders=1;
  assert.doesNotMatch(summary(),/Aucun nouvel ordre/);
  assert.match(card(homeBrief(homeStatus(),{},ledger,{},now),"Petits budgets"),/indisponible/);
  delete ledger.robots[1].weeks[0].returns["20"].net;
  assert.match(summary(),/Pas encore de bilan/);
  ledger.robots[1].weeks[0].returns["20"].net=0;
  ledger.observations.pop();
  assert.match(summary(),/Pas encore de bilan/);
});

test("the verdict does not wait for replay and survives optional and dashboard failures",async()=>{
  const validation=code.slice(code.indexOf("function validateReport("),code.indexOf("function render(data,"));
  const boot=code.slice(init,code.indexOf("\n\nfunction money",init));
  const valid={schema:1,paper_only:true,real_orders:false,robots:[],generations:[],decisions:[]};
  const response=data=>({ok:true,json:async()=>data});
  for(const [main,error] of [[valid,false],[{...valid,real_orders:true},true],[null,true]]){
    let finish;
    const replay=new Promise(resolve=>{finish=resolve;});
    const log=[],notice={hidden:true};
    const run=vm.runInNewContext(validation+boot,{
      fetch:p=>p.endsWith("/replay.json")?replay:p==="./status.json"?response(main):Promise.reject(Error("offline")),
      reportRequestOptions:()=>({}),
      renderHome:(d,...extras)=>{assert.equal(d,main);log.push(extras.length?"enriched":"verdict");},
      render:()=>{log.push("dashboard");throw Error("dashboard failure");},
      applyLoadFailure:()=>log.push("fatal"),record:x=>x,$:()=>notice,
      replace:()=>log.push("activity"),fields:x=>x,labActivity:()=>({})
    });
    try {
      await new Promise(resolve=>setImmediate(resolve));
      assert.deepEqual(log,error?["fatal"]:["verdict","enriched"]);
    } finally { finish(response({}));await run; }
    assert.deepEqual(log,error?["fatal"]:["verdict","enriched","dashboard","activity"]);
    assert.equal(notice.hidden,error);
  }
});

const capitalHTML=fs.readFileSync(path.join(__dirname,"../docs/v3/capital.html"),"utf8");
const capitalScript=capitalHTML.split('<script>')[1].split('</script>')[0];
function capitalView(search,payload){
  const source=capitalScript.slice(0,capitalScript.indexOf("fetch('capital.json'"));
  return vm.runInNewContext(source+"\n({live, cap, summary:(n,asset='')=>weeklyRecap(payload,n,payload.robots.filter(r=>!asset||r.spec.assets.includes(asset)),asset), monthly:(n,asset='')=>monthlyRecap(payload,n,payload.robots.filter(r=>!asset||r.spec.assets.includes(asset)),asset), completeMonth:end=>completeMonth(payload,end)})",{
    location:{search},URLSearchParams,payload
  });
}
const dates=Array.from({length:15},(_,i)=>({day:"2026-12-"+(13+i)}));
function rollover(){
  const p={as_of:"2026-12-27",observations:dates,robots:[{id:"sol",spec:{assets:["SOL"]},weeks:[
    {end:"2026-12-20",returns:{20:{net:0,orders:0}}},
    {end:"2026-12-27",returns:{20:{net:null,orders:1}}}
  ]}]};
  return p;
}
test("capital deep link preserves requested week on rollover and history default",()=>{
  const p=rollover();
  assert.equal(capitalView("",p).live,false);
  assert.equal(capitalView("",p).cap,20);
  const old=capitalView("?period=forward&week=2026-12-20",p);
  assert.equal(old.live,true);
  assert.equal(old.cap,100);
  assert.match(old.summary(20),/14\/12\/2026 au 20\/12\/2026.*Aucun nouvel ordre.*Stables : 1/);
  assert.match(capitalView("?period=forward",p).summary(20,"SOL"),/21\/12\/2026 au 27\/12\/2026.*SOL.*1 nouvel ordre.*Sans résultat mesurable : 1/);
  for(const date of ["2026-12-19","2026-12-32","2027-01-03","bad",""])
    assert.match(capitalView("?period=forward&week="+date,p).summary(20),/semaine demandée n’est pas disponible/);
});
test("capital recap never converts missing week, missing anchor, or missing orders to zero",()=>{
  const p=rollover();
  const url="?period=forward&week=2026-12-20";
  assert.match(capitalView(url,p).summary(50),/Bilan incomplet/);
  p.robots[0].weeks[0].returns[20].orders=null;
  assert.match(capitalView(url,p).summary(20),/Bilan incomplet/);
  p.observations=p.observations.slice(1);
  assert.match(capitalView(url,p).summary(20),/Pas encore de bilan complet/);
});


function monthLedger(){
  const start="2026-12-13",as_of="2027-02-01",day=86400000;
  const observations=Array.from({length:1+(Date.parse(as_of)-Date.parse(start))/day},(_,i)=>({day:new Date(Date.parse(start)+i*day).toISOString().slice(0,10)}));
  return {start,as_of,observations,robots:[
    {id:"sol",spec:{assets:["SOL"]},months:[{end:"2027-01-31",returns:{20:{net:1.5,orders:2}}}]},
    {id:"eth",spec:{assets:["ETH"]},months:[{end:"2027-01-31",returns:{20:{net:0,orders:0}}}]},
    {id:"btc",spec:{assets:["BTC"]},months:[{end:"2027-01-31",returns:{20:{net:null,orders:1}}}]},
  ]};
}
test("calendar months exclude partial first month, and no fabricated months are rendered",()=>{
  const p=monthLedger();
  p.as_of="2026-12-21";
  const view=capitalView("?period=forward",p);
  assert.match(view.monthly(20),/Aucun mois complet mesuré.*01\/01\/2027 au 31\/01\/2027/);
  assert.equal(view.completeMonth("2026-12-31"),false);
  p.as_of="2027-01-30";
  assert.match(view.monthly(20),/Aucun mois complet mesuré/);
  p.as_of="2027-01-31";
  assert.equal(view.completeMonth("2027-01-31"),true);
  assert.match(view.monthly(20),/01\/01\/2027 au 31\/01\/2027.*3 nouveaux ordres.*hausse : 1.*Stables : 1.*Sans résultat mesurable : 1/);
  p.as_of="2027-02-01";
  assert.match(view.monthly(20,"SOL"),/SOL.*2 nouveaux ordres.*hausse : 1.*Stables : 0/);
});
test("monthly recap distinguishes missing month snapshots, gaps, duplicate rows and unknown returns",()=>{
  const p=monthLedger(),view=capitalView("?period=forward",p);
  assert.match(view.monthly(50),/indisponible/);
  p.robots[1].months.push(structuredClone(p.robots[1].months[0]));
  assert.match(view.monthly(20),/indisponible/);
  p.robots[1].months.pop();
  p.robots[1].months[0].returns[20].orders=null;
  assert.match(view.monthly(20),/indisponible/);
  p.robots[1].months[0].returns[20].orders=0;
  p.observations=p.observations.filter(x=>x.day!=="2026-12-31");
  assert.match(view.monthly(20),/clôtures manquantes/);
  p.start="2027-01-01";
  assert.match(view.monthly(20),/3 nouveaux ordres/);
  p.observations=p.observations.filter(x=>x.day!=="2027-01-15");
  assert.match(view.monthly(20),/clôtures manquantes/);
});
