"use strict";

const $ = id => document.getElementById(id);
const list = x => Array.isArray(x) ? x : [];
const record = x => x && typeof x === "object" && !Array.isArray(x) ? x : {};
const finite = x => typeof x === "number" && Number.isFinite(x);
const fr = new Intl.NumberFormat("fr-FR", {maximumFractionDigits: 2});
const pct = n => finite(n) ? fr.format(n) + " %" : "—";
const integer = n => finite(n) ? fr.format(n) : "—";
const initial = x => typeof x === "string" ? x.replaceAll("_", " ") : "—";
const statuses = {
  observing: "En observation", paper_observing: "En observation", assessing: "En observation",
  pending: "En attente", awaiting: "En attente", awaiting_first_bar: "En attente",
  awaiting_data: "En attente", awaiting_forward: "En attente", awaiting_observations: "En attente",
  paper_validated: "Validé en simulation", provisional:"Validation provisoire",
  rejected: "Non retenu", archived: "Archivé", failed: "Échec", success: "Réussi",
  active: "Actif", running: "En cours", unavailable: "Indisponible",
  backup: "Repli local", cached: "Réponse en cache", fresh: "Réponse récente",
  recent: "Réponse récente", stale: "Données périmées", data_unavailable:"Collecte indisponible",
  gemini_hypotheses_available:"Hypothèses Gemini disponibles", no_new_compatible_hypotheses:"Aucune nouvelle hypothèse compatible",
  local_fallback:"Repli déterministe local", gemini_structured:"Hypothèse structurée Gemini", proposed_not_tested:"Proposée, non testée",
  prospective_paper:"Simulation prospective", historical_holdout_not_proof:"Hors échantillon historique, non probant",
  cash_research:"En liquidités, recherche en cours",
  expansion: "Expansion", improvement: "Amélioration", combination: "Combinaison", exploration: "Exploration",
  bullish: "Haussier", bearish: "Baissier", neutral: "Neutre", sideways: "Latéral", high_volatility:"Volatilité élevée", range:"Latéral", collected:"Collectée", improve:"Amélioration", combine:"Combinaison", explore:"Exploration", historical_gate_failed:"Filtre historique non franchi", launched:"Candidat initialisé",
  risk_on: "Prise de risque", risk_off: "Risque réduit", choppy: "Instable"
};
const status = s => typeof s==="string"&&Object.hasOwn(statuses,s) ? statuses[s] : initial(s);
const time = s => {
  if (typeof s !== "string") return "Non renseigné";
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? "Non renseigné" :
    new Intl.DateTimeFormat("fr-FR", {dateStyle:"medium",timeStyle:"short",timeZone:"UTC"}).format(d) + " UTC";
};
function el(tag, value = null, cls = "") {
  const x = document.createElement(tag);
  if (value !== null) x.textContent = String(value);
  if (cls) x.className = cls;
  return x;
}
function empty(message) { return el("p", message, "empty"); }
function replace(id, ...nodes) { $(id).replaceChildren(...nodes); }
function fields(entries) {
  const d = el("dl", null, "detail-list");
  for (const [k,v] of entries.filter(([,v]) => v !== null && v !== undefined)) {
    d.append(el("dt",k),el("dd",v));
  }
  return d.childElementCount ? d : empty("Aucun détail publié.");
}
function detail(title, pairs) {
  const node = el("details");
  node.append(el("summary",title), fields(pairs));
  return node;
}
function stack(items, blank) {
  if (!items.length) return empty(blank);
  const x = el("div",null,"stack"); x.append(...items); return x;
}
function table(headers, rows, blank) {
  if (!rows.length) return empty(blank);
  const wrapper = el("div",null,"scroll-table");
  wrapper.tabIndex = 0;
  wrapper.setAttribute("role","region");
  wrapper.setAttribute("aria-label","Tableau défilant");
  const t = el("table"), h = el("thead"), hr = el("tr"), b = el("tbody");
  for (const k of headers) {const c=el("th",k);c.scope="col";hr.append(c);}
  h.append(hr);
  for (const row of rows) {
    const tr=el("tr");
    for (const entry of row) {
      const td=el("td");
      if (entry instanceof Node) td.append(entry);
      else td.textContent=entry ?? "—";
      tr.append(td);
    }
    b.append(tr);
  }
  t.append(h,b);wrapper.append(t);return wrapper;
}
function link(uri) {
  if (typeof uri !== "string") return null;
  try {
    const u = new URL(uri, location.href);
    const sameProject = u.origin === location.origin && !u.pathname.includes("\\");
    const trustedRepo = u.origin === "https://github.com" && /^\/SeikoChillBot\/AI-Trading(?:\/|$)/.test(u.pathname);
    if ((sameProject || trustedRepo) && /^https?:$/.test(u.protocol)) return u.href;
  } catch { /* malformed URL */ }
  return null;
}
function resource(item) {
  const href = link(item.href || item.url);
  const x = el(href ? "a" : "div",null,"stack-item");
  if (href) x.href = href;
  x.append(el("strong", item.label || item.name || initial(item.kind)),el("small",item.description || initial(item.kind)));
  return x;
}
function navigate() {
  const raw = location.hash.slice(1);
  if (raw === "main") return;
  const id = ["recap","vue","robots","pistes","recherche","archives","operations"].includes(raw) ? raw : "recap";
  document.body.dataset.labView=id;
  document.querySelectorAll(".view").forEach(s=>{s.hidden=s.id!==id;});
  document.querySelectorAll(".tabs a").forEach(a=>{
    if(a.hash==="#" + id) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  });
}
window.addEventListener("hashchange",navigate);
navigate();

function readings(robot) {
  const latest = record(robot.latest), results = record(latest.results);
  const last = record(list(robot.history).at(-1));
  const ret = m => finite(m?.net_pct) ? m.net_pct : finite(m?.net) ? m.net*100 : null;
  return {
    equity:last.equity ?? results.strategy?.end_equity,
    net:last.net_pct ?? ret(results.strategy), hold:last.hold_pct ?? ret(results.hold),
    cash:last.cash_pct ?? ret(results.cash), stress:last.stress_pct ?? ret(results.stress),
    drawdown:last.drawdown_pct ?? results.strategy?.drawdown_pct ??
      (finite(results.strategy?.drawdown) ? results.strategy.drawdown*100 : null),
    days:last.observations ?? latest.observations,
    trades:last.closed_trades ?? results.strategy?.closed_trades ?? results.strategy?.closed,
    stage:robot.status ?? last.status ?? latest.status,
    eligible:robot.status === "paper_validated"
  };
}
function dotPct(n) { return el("span",pct(n),finite(n)&&n>0?"positive":finite(n)&&n<0?"negative":""); }
function origin(value) {
  if (typeof value === "string") return status(value);
  const v=record(value); return status(v.type || v.kind || v.source);
}
function specName(robot) { return record(robot.spec).family || robot.id || "Robot"; }
function robotName(robot) { return initial(specName(robot)) + " · " + (list(robot.spec?.assets).join(" / ") || robot.id || "—"); }
function parents(robot) {
  return list(robot.parents).map(p=>typeof p === "string" ? p : String(p.id || p.robot_id || p.ref || "—")).join(", ");
}
function ranking(robots, initialCapital) {
  const filter = $("robot-filter");
  const states = [...new Set(robots.map(r=>readings(r).stage).filter(s=>typeof s==="string"))];
  for (const s of states) { const opt=el("option",status(s)); opt.value=s;filter.append(opt); }
  const sorted = [...robots].sort((a,b)=>{
    const x=readings(a), y=readings(b);
    const xv=finite(x.net)?x.net:-Infinity, yv=finite(y.net)?y.net:-Infinity;
    return Number(y.eligible)-Number(x.eligible) || (xv===yv ? 0 : yv-xv) || String(a.id).localeCompare(String(b.id));
  });
  const render = () => {
    const active=sorted.filter(r=>!filter.value||readings(r).stage===filter.value);
    replace("ranking",table(["Stratégie","État","Départ fictif","Valeur fictive","Net","Hold","Cash","Frais ×2","Repli max.","Jours","Clôtures"],active.map(r=>{
      const v=readings(r), label=el("strong",robotName(r));
      label.append(el("small",r.id || "—"));
      return [label,el("span",status(v.stage),"tag"),money(initialCapital),capitalCell(v,initialCapital),dotPct(v.net),dotPct(v.hold),dotPct(v.cash),dotPct(v.stress),pct(v.drawdown),integer(v.days),integer(v.trades)];
    }),"Aucune mesure prospective pour ce filtre."),el("p","Classé par validation en simulation puis par rendement net observé. Un résultat préliminaire n’est pas une preuve.","subnote"));
  };
  filter.onchange=render;render();
}
function countCards(robots, generations) {
  const cards=[
    ["Robots V3",robots.filter(r=>readings(r).stage!=="archived").length,"Candidats et robots suivis"],
    ["Validés en simulation",robots.filter(r=>readings(r).eligible&&readings(r).stage!=="archived").length,"Sur données prospectives"],
    ["Observations disponibles",robots.filter(r=>finite(readings(r).net)).length,"Robots avec mesures publiées"],
    ["Générations",generations.length,"Groupes enregistrés depuis la V3"]
  ];
  replace("summary",...cards.map(([label,value,note])=>{
    const d=el("div",null,"card");d.append(el("small",label),el("strong",value),el("small",note));return d;
  }));
}
function plot(robot, historical=false, replays={}) {
  const scope=historical?record(replays[robot.id]):{};
  const points=list(historical?scope.points:robot.history).filter(x=>typeof x.as_of==="string"&&Number.isFinite(Date.parse(x.as_of))&&[x.net_pct,x.hold_pct,x.cash_pct,x.stress_pct].some(finite));
  const svgNs="http://www.w3.org/2000/svg";
  const values=points.flatMap(x=>[x.net_pct,x.hold_pct,x.cash_pct,x.stress_pct]).filter(finite);
  if (!values.length) {replace("chart",empty(historical?"Aucun graphique historique identifié pour ce robot.":"Le robot commence en liquidités. Aucune bougie prospective publiée pour ce robot ; les mesures apparaîtront après sa première journée complète."));return;}
  const low=Math.min(0,...values),high=Math.max(0,...values),pad=Math.max((high-low)*.115,.2);
  const w=730,h=220,L=65,R=710,T=15,B=181;
  const ypos=v=>B-(v-low+pad)/(high-low+2*pad)*(B-T);
  const firstMs=Date.parse(points[0].as_of),lastMs=Date.parse(points.at(-1).as_of);
  const xpos=i=>firstMs===lastMs?(L+R)/2:L+(Date.parse(points[i].as_of)-firstMs)/(lastMs-firstMs)*(R-L);
  const svg = document.createElementNS(svgNs,"svg");
  svg.setAttribute("viewBox","0 0 "+w+" "+h);svg.classList.add("chart-canvas");svg.setAttribute("role","img");
  svg.setAttribute("aria-label",(historical?"Rendement simulé historique":"Rendement net prospectif")+" en pourcentage, comparé à Hold, Cash et aux frais doublés");
  const draw=(name,attrs,value)=>{
    const n=document.createElementNS(svgNs,name);Object.entries(attrs).forEach(([k,v])=>n.setAttribute(k,v));
    if(value!==undefined)n.textContent=value;svg.append(n);return n;
  };
  for(let i=0;i<5;i++){
    const amount=(low-pad)+(high-low+2*pad)*i/4,y=ypos(amount);
    draw("line",{x1:L,x2:R,y1:y,y2:y,class:"chart-grid"});
    draw("text",{x:L-6,y:y+5,"text-anchor":"end",class:"chart-label"},fr.format(amount));
  }
  const legend=el("div",null,"chart-legend");
  const series=[["net_pct","Robot","#9bf2c9"],["hold_pct","Hold","#92baff"],["cash_pct","Cash","#b0bdb7"],["stress_pct","Frais ×2","#f6cb84"]];
  for(const [key,name,color] of series) {
    let path="",wasDrawn=false;
    points.forEach((v,i)=>{
      if(!finite(v[key])){wasDrawn=false;return;}
      path+=(wasDrawn?"L":"M")+xpos(i)+" "+ypos(v[key]);wasDrawn=true;
    });
    if(!path)continue;
    draw("path",{d:path,fill:"none",stroke:color,"stroke-width":2.5,"stroke-linecap":"round","stroke-linejoin":"round"});
    if(points.length<=12)points.forEach((v,i)=>{if(finite(v[key]))draw("circle",{cx:xpos(i),cy:ypos(v[key]),r:3,fill:color});});
    const label=el("span");const swatch=el("i",null,"legend-swatch");swatch.style.backgroundColor=color;
    label.append(swatch,document.createTextNode(name));legend.append(label);
  }
  for(const [x,p,anchor] of points.length===1?[[(L+R)/2,points[0],"middle"]]:[[L,points[0],"start"],[R,points.at(-1),"end"]]){
    draw("text",{x,y:209,"text-anchor":anchor,class:"chart-label"},p.as_of.slice(0,10));
  }
  const caption=el("p",historical?`${points.length} bougies · du ${scope.start} au ${scope.end} · backtest historique, aucune preuve prospective.`:`${points.length} publication${points.length>1?"s":""} · rendement cumulé depuis le premier jour du robot.`,"chart-caption");
  replace("chart",svg,legend,caption);
}
function chart(robots,replays){
  const options=$("chart-options"),select=$("chart-robot"),mode=$("chart-mode");
  if(!robots.length){replace("chart",empty("Aucun robot V3 disponible."));return;}
  const items=robots;
  items.forEach((r,i)=>{const opt=el("option",robotName(r)+" · "+String(r.id).slice(-5));opt.value=i;select.append(opt);});
  mode.value=robots.some(r=>list(r.history).some(x=>finite(x.net_pct)))?"prospective":"historical";
  options.hidden=false;
  const draw=()=>{const historical=mode.value==="historical";$("chart-scope").textContent=historical?"Backtest historique · hors échantillon":"Simulation prospective · après lancement";plot(items[Number(select.value)],historical,replays);};
  select.onchange=draw;mode.onchange=draw;draw();
}
function generationsView(generations,robots) {
  replace("generations",stack([...generations].reverse().map(g=>detail("Génération " + (g.id ?? "—"),[
    ["Départ après",time(g.launched_after ?? g.as_of)],["Robots",list(g.robot_ids).length],
    ...Object.entries(record(g.allocation)).map(([k,v])=>[status(k),typeof v==="number"?integer(v):null])
  ])),"Aucune génération enregistrée."));
  replace("lineage",stack(robots.map(r=>detail(robotName(r),[
    ["Identifiant",r.id],["Génération",r.generation],["Origine",origin(r.origin)],
    ["Parents",parents(r)||"Aucun parent V3 enregistré"],["Gel",time(r.launched_after)],
    ["Références",list(r.evidence_refs).map(ref=>typeof ref==="string"?ref:ref?.id||ref?.source).filter(Boolean).join(", ")||null],
    ["Fenêtre",record(r.spec).lookback],["Historique",r.historical?.passed===true?"Filtre franchi":r.historical?.passed===false?"Filtre non franchi":null],
    ["Jours manquants",list(r.missed_observations).length],
    ...Object.entries(record(r.latest?.checks)).filter(([,v])=>typeof v==="boolean").map(([k,v])=>[initial(k),v?"Oui":"Non"])
  ])),"Aucun lien de généalogie publié."));
}
function researchView(research,robots,bench) {
  const src=research.source??research.provider??research.provenance?.source;
  const hypotheses=list(research.proposals ?? research.hypotheses ?? research.accepted);
  const head=fields([
    ["Source",typeof src==="string"?initial(src):null],
    ["État",research.status||research.state?status(research.status??research.state):null],
    ["Dernier appel du modèle",research.model_last_called_at||research.model_called_at?time(research.model_last_called_at??research.model_called_at):null],
    ["Rapport produit",research.generated_at?time(research.generated_at):null],
    ["Disponibilité",research.availability_reason?initial(research.availability_reason):null],
    ["Cache",typeof research.used_cache==="boolean"?research.used_cache?"Oui":"Non":null],
    ["Rejetées",research.rejections?list(research.rejections).length:finite(research.rejected_count)?research.rejected_count:null]
  ]);
  const proposals=stack(hypotheses.map(p=>detail(initial(p.spec?.family??p.family??p.logic??p.id),[
    ["Actifs",list(p.spec?.assets??p.assets).join(" / ")||p.asset||null],["Provenance",origin(p.origin??p.source)],
    ["Hypothèse",p.rationale??p.hypothesis],["Objectif",p.goal],["Parents",list(p.parent_ids).join(", ")||null],
    ["Témoins",list(p.test?.controls).join(" / ")||null],["Résultat",p.result??(p.status?status(p.status):null)]
  ])),"Aucune hypothèse compatible publiée pour ce cycle.");
  const rejections=list(research.rejections);
  const benchRows=list(bench);
  const benchResults=stack(benchRows.slice(-12).reverse().map(b=>detail(initial(b.family)+" · "+list(b.assets).join(" / "),[
    ["Provenance",origin(b.source)],["Fenêtre d’entraînement",b.first_day+" → "+b.last_day],
    ["Net",pct(b.net_pct)],["Net frais ×2",pct(b.double_fee_net_pct)],
    ["Hold",pct(b.hold_net_pct)],["Cash",pct(b.cash_net_pct)],["Allers-retours",integer(b.closed_trades)],
    ["Ordres simulés",integer(b.filled_orders)],["Repli maximal",pct(b.drawdown_pct)],
    ["Robots au comportement redondant",integer(list(b.redundant_with).length)]
  ])),"Aucun diagnostic publié dans ce rapport.");
  replace("research",head,el("p","Banc de recherche · entraînement uniquement","subnote"),
    el("p",benchRows.length+" diagnostic(s). Derniers 12 affichés. Ni test hors échantillon, ni validation prospective.","subnote"),benchResults,el("p","Hypothèses structurées","subnote"),proposals,
    ...(rejections.length?[el("p","Propositions écartées","subnote"),stack(rejections.map(r=>detail(initial(r.kind),[["Motif",initial(r.reason)]])),"")]:[]));
  const findings=list(research.findings);
  if(findings.length){
    replace("diagnostics",stack(findings.map(f=>detail(initial(f.family)+" · "+(list(f.assets).join(" / ")||f.robot_id||"—"),[
      ["Périmètre",status(f.scope)],["Robot",f.robot_id],["Net",pct(f.net_pct)],["Frais ×2",pct(f.double_fee_net_pct)],
      ["Écart avec Hold",pct(f.excess_vs_hold_points)],["Écart avec Cash",pct(f.excess_vs_cash_points)],
      ["Repli max.",pct(f.drawdown_pct)],["Observations",integer(f.observations)],["Clôtures",integer(f.closed_trades)],
      ["Frais fictifs",finite(f.fees)?integer(f.fees):null],["Rotation",finite(f.turnover_pct)?pct(f.turnover_pct):null],
      ["Régime défavorable",f.worst_regime?status(f.worst_regime):null],
      ["Régime favorable",f.best_regime?status(f.best_regime):null],
      ...list(f.diagnostics).filter(d=>typeof d==="string").map((d,i)=>["Observation "+(i+1),d])
    ])),""));
    return;
  }
  let observations=[];
  for(const r of robots){
    const m=record(r.latest?.results?.strategy), d=record(m.diagnostics ?? m.causes ?? m.attribution);
    const rows=[...Object.entries(d).filter(([,v])=>finite(v)||typeof v==="string").map(([k,v])=>[initial(k),finite(v)?integer(v):v])];
    const v=readings(r);
    if(finite(v.net))rows.unshift(["Net",pct(v.net)],["Frais doublés",pct(v.stress)]);
    if(finite(m.fees_paid??m.fees))rows.push(["Frais fictifs",integer(m.fees_paid??m.fees)]);
    if(finite(m.turnover))rows.push(["Rotation",integer(m.turnover)]);
    const descriptive=list(m.causes ?? m.diagnostics ?? m.notes);
    descriptive.forEach((x,i)=>{if(typeof x==="string")rows.push(["Observation "+(i+1),initial(x)]);});
    if(rows.length)observations.push(detail(robotName(r),rows));
  }
  replace("diagnostics",stack(observations,"Pas encore d’observations prospectives permettant de décrire les pertes ou réussites."));
}
const activityInstant = s => typeof s==="string" && /T.*(?:Z|[+-]\d{2}:\d{2})$/i.test(s) &&
  Number.isFinite(Date.parse(s)) ? Date.parse(s) : null;
const publishedTime = (s,now=Date.now()) => {
  const ms=activityInstant(s);
  return ms!==null && ms<=now ? time(s) : "Non renseignée";
};
function labActivity(data, flux, now=Date.now()) {
  const utcDay = s => typeof s==="string" && /^\d{4}-\d{2}-\d{2}$/.test(s) &&
    Number.isFinite(Date.parse(s)) && new Date(s).toISOString().slice(0,10)===s ? s : null;
  const health=record(data.health), science=record(data.science);
  const day=utcDay(health.last_bar);
  const expected=new Date(now-86400000).toISOString().slice(0,10);
  const unhealthy=["stale","unavailable","error","data_unavailable"].includes(health.state);
  const bar=day ? day+" (UTC)" : "Non renseignée";
  const daily=unhealthy ? "Collecte signalée en défaut · dernière journée publiée : "+bar :
    day && day<expected ? "En attente de la dernière journée close · publiée : "+bar :
    day ? "Dernière journée publiée : "+bar : "Dernière journée publiée : non renseignée";
  const paper=data.paper_only===true&&data.real_orders===false;
  const robots=list(data.robots);
  const observing=robots.filter(r=>r?.status==="observing").length;
  const orders=robots.map(r=>record(r?.latest?.results?.strategy));
  const completeOrders=paper&&!unhealthy&&!!day&&day===utcDay(data.as_of)&&robots.length>0&&orders.every(r=>
    r.paper_only===true && r.real_orders===false && utcDay(r.start) && r.end===day &&
    Number.isSafeInteger(r.filled_orders)&&r.filled_orders>=0);
  const fills=completeOrders ? orders.reduce((sum,r)=>sum+r.filled_orders,0) : null;
  const activity=paper&&robots.length ? observing+" sur "+robots.length+" robots en observation · "+
    (Number.isSafeInteger(fills) ? integer(fills)+(fills===1 ? " exécution fictive cumulée" : " exécutions fictives cumulées")+
      " depuis le lancement individuel (pas un compteur du jour)." :
      "Cumul des exécutions non confirmé dans le rapport.") :
    "Activité prospective non renseignée.";
  const end=activityInstant(flux.window_end), start=activityInstant(flux.window_start);
  let stream="Dernier créneau : non renseigné.";
  if(flux.schema===1&&flux.source==="Kraken Spot"&&flux.scope==="market_observation_only"&&
      start!==null&&end!==null&&end-start===1800000&&end<=now) {
    const assets=["BTC","ETH","SOL"].map(k=>record(flux.assets?.[k]));
    const all=assets.every(a=>a.volume?.status==="observed"&&a.prints?.status==="observed"&&activityInstant(a.prints?.coverage_to)===end);
    const any=assets.some(a=>a.volume?.status==="observed"||["observed","partial"].includes(a.prints?.status));
    const coverage=all ? "complète" : any ? "partielle" : "non confirmée";
    stream="Créneau clos à "+time(flux.window_end)+" · couverture "+coverage+
      (flux.collection_mode==="dot_fallback" ? " · collecte de secours" : "")+
      (now-end>45*60000 ? " · dernier créneau ancien" : "");
  }
  const lastCall=activityInstant(science.model_called_at);
  const scienceState=science.state==="no_new_compatible_hypotheses" ? "Aucune nouvelle hypothèse compatible dans le rapport." :
    science.state ? status(science.state)+"." : "État non renseigné.";
  const research=scienceState + (science.used_cache===true ? " Réponse Gemini en cache." : "") +
    (lastCall!==null && lastCall<=now ? " Dernier appel : "+time(science.model_called_at)+"." : "");
  return [
    ["Bougies journalières",daily],
    ["Rapport V3 publié",publishedTime(data.generated_at,now)],
    ["Flux Kraken (observation, par créneau de 30 min)",stream],
    ["Simulation V3",activity],
    ["Recherche",research],
  ];
}
const homeDay = value => {
  if(typeof value!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(value))return null;
  const ms=Date.parse(value);
  return Number.isFinite(ms)&&new Date(ms).toISOString().slice(0,10)===value ? value : null;
};
const homeDate = day => new Intl.DateTimeFormat("fr-FR",{day:"numeric",month:"long",timeZone:"UTC"}).format(new Date(day));
function homeBrief(data, flux={}, capital={}, equity={}, now=Date.now()) {
  const simulated = report => report?.paper_only===true&&report.real_orders===false;
  const lastDay=new Date(now-86400000).toISOString().slice(0,10);
  const day=homeDay(data.as_of), health=record(data.health), science=record(data.science);
  const robots=list(data.robots);
  const snapshot=simulated(data)&&day&&day<=lastDay&&robots.length>0&&robots.every(r=>
    ["observing","provisional","paper_validated","archived"].includes(r?.status));
  const validated=snapshot?robots.filter(r=>r.status==="paper_validated").length:null;
  const results=snapshot?robots.map(r=>list(r.history).at(-1)):[];
  const comparable=!!results.length&&results.every(r=>r?.as_of===day&&finite(r.net_pct));
  const counts=comparable?[results.filter(r=>r.net_pct>0).length,
    results.filter(r=>r.net_pct===0).length,results.filter(r=>r.net_pct<0).length]:null;
  const quality=snapshot&&health.state==="collected"&&health.last_bar===day&&day===lastDay;
  const headline=validated===null?"Résultats de la simulation non confirmés.":
    validated===0?"Aucun robot n’a encore passé les critères de rentabilité du labo.":
    validated+" sur "+robots.length+" ont passé les critères en simulation, pas en réel.";
  const context=snapshot?`Bilan au ${homeDate(day)} : ${robots.length} stratégies crypto testées avec de l’argent fictif.`+
    (counts?` Depuis leur lancement, ${counts[0]} en hausse, ${counts[1]} à l’équilibre, ${counts[2]} en baisse après frais.`:"")+
    (quality?"":" Le rapport n’est pas confirmé à jour."):"Le dernier bilan exploitable n’est pas disponible.";
  const next="La suite : regarder les résultats sur des semaines complètes, puis vérifier sur la durée que les stratégies battent l’achat sans revente et l’argent laissé de côté, même avec des frais doublés.";

  const start=activityInstant(flux.window_start),end=activityInstant(flux.window_end);
  const windowOK=flux.schema===1&&flux.source==="Kraken Spot"&&flux.scope==="market_observation_only"&&
    start!==null&&end!==null&&end-start===1800000&&end<=now;
  const assets=windowOK?["BTC","ETH","SOL"].map(k=>record(flux.assets?.[k])):[];
  const full=windowOK&&assets.every(a=>a.volume?.status==="observed"&&a.prints?.status==="observed"&&activityInstant(a.prints.coverage_to)===end);
  const seen=windowOK&&assets.some(a=>a.volume?.status==="observed"||["observed","partial"].includes(a.prints?.status));
  const market=!windowOK?"Dernier relevé non disponible.":(full?"Relevé complet.":seen?"Relevé incomplet.":"Couverture non confirmée.")+
    " Dernière demi-heure close à "+time(flux.window_end)+"."+(now-end>45*60000?" Ce relevé est ancien.":"");

  const capitalDay=homeDay(capital.as_of);
  const capitalRobots=list(capital.robots);
  const capitalOK=simulated(capital)&&capitalDay&&capitalDay<=lastDay&&capitalRobots.length>0;
  let budget="Dernier bilan des budgets fictifs indisponible.";
  if(capitalOK){
    const days=new Set(list(capital.observations).map(x=>homeDay(x?.day)));
    const fullWeek=week=>{
      const finish=homeDay(week?.end);
      if(!finish||finish>capitalDay||new Date(finish).getUTCDay()!==0)return false;
      const amounts=["20","50","100","1000"];
      for(let i=0;i<8;i++){
        if(!days.has(new Date(Date.parse(finish)-i*86400000).toISOString().slice(0,10)))return false;
      }
      return capitalRobots.every(r=>list(r.weeks).some(w=>w?.end===finish&&amounts.every(a=>
        Object.hasOwn(record(w.returns?.[a]),"net")&&(w.returns[a].net===null||finite(w.returns[a].net)))));
    };
    const weeks=list(capitalRobots[0].weeks).filter(fullWeek).map(w=>w.end).sort();
    const latestWeek=weeks.at(-1);
    const noOrders=latestWeek&&capitalRobots.every(r=>{
      const w=list(r.weeks).find(entry=>entry?.end===latestWeek);
      return ["20","50","100","1000"].every(a=>w?.returns?.[a]?.orders===0);
    });
    budget=`Dernier suivi au ${homeDate(capitalDay)}. `+
      (latestWeek?`Dernière semaine complète publiée : jusqu’au ${homeDate(latestWeek)}.`+
        (noOrders?" Aucun nouvel ordre simulé cette semaine.":""):
        "Pas encore de bilan sur une semaine complète.");
  }
  const research=simulated(data)&&simulated(science)&&science.state?
    (science.used_cache===true?"Le dernier rapport réutilise une analyse de Gemini, sans nouvelle réponse.":
     science.state==="no_new_compatible_hypotheses"?"Pas de nouvelle idée compatible dans le dernier rapport.":
     science.state==="gemini_hypotheses_available"?"Des idées de Gemini sont disponibles pour des essais, pas des stratégies validées.":
     "La recherche continue ; une piste historique ne prouve pas un gain futur.") :
    "Le dernier point de recherche n’est pas disponible.";
  const bourse=simulated(equity)&&equity.status==="source_not_configured"?
    "Les essais sur actions et fonds cotés sont préparés. Ils n’ont pas démarré faute de données configurées.":
    simulated(equity)&&homeDay(equity.last_session)&&equity.last_session<=lastDay?
      `Dernière séance publiée : ${homeDate(equity.last_session)}. Simulations séparées de la crypto.`:
      "État des simulations boursières non confirmé.";
  const sameDay=!!snapshot&&robots.every(r=>list(r.history).at(-1)?.as_of===day);
  const samples=sameDay?robots.map(r=>list(r.history).at(-1).observations):[];
  const days=samples.length&&samples.every(x=>Number.isSafeInteger(x)&&x>=0)?
    [Math.min(...samples),Math.max(...samples)]:null;
  const liveHeadline=validated===null?"Le bilan n’est pas disponible.":
    validated===0?"On ne sait pas encore.":validated+" sur "+robots.length+" ont passé les critères en simulation.";
  const liveContext=snapshot?
    (validated===0?`Aucune des ${robots.length} méthodes testées n’a encore fait ses preuves.`:
      "Ça ne veut pas dire que ces méthodes gagneraient avec de l’argent réel.")+
    (counts?` Au ${homeDate(day)} : ${counts[0]} en hausse, ${counts[1]} stables, ${counts[2]} en baisse depuis le début de leur test.`:"")+
    (quality?"":" Le rapport n’est pas confirmé à jour."):"Les résultats ne sont pas confirmés pour le moment.";
  const proof=days&&days[0]===days[1]?
    `Le dernier bilan couvre ${days[0]} ${days[0]===1?"jour":"jours"} de simulation pour chaque méthode. Un solde qui monte peut simplement suivre le marché : la position n’a pas forcément été revendue.`:
    "Une hausse sur quelques jours ne démontre pas qu’une méthode fonctionne sur la durée.";
  return {headline,context,next,liveHeadline,liveContext,proof,cards:[
    ["Petits budgets",budget,"./capital.html?period=forward","Voir le bilan par budget"],
    ["Gros échanges crypto",market,"./flux.html","Voir les relevés"],
    ["Recherche",research,"#recherche","Voir les idées et essais"],
    ["Bourse",bourse,"./bourse/","Voir l’état de la bourse"]
  ]};
}
function renderHome(data,flux,capital,equity) {
  const b=homeBrief(data,flux,capital,equity);
  replace("home-verdict",el("p",b.liveHeadline,"home-lead"),el("p",b.liveContext,"home-context"));
  $("recap-proof").textContent=b.proof;
  $("recap-next").textContent=b.next;
  const items=el("ul",null,"recap-track");
  for(const [title,copy,href,label] of b.cards){
    const row=el("li"), link=el("a",label);
    link.href=href;
    row.append(el("strong",title),el("p",copy),link);
    items.append(row);
  }
  replace("home-progress",items);
}
function operationsView(data){
  const market=record(data.market??data.data), health=record(data.health);
  const workflows=data.workflows??data.workflow??(health.workflow?[{...health.workflow,name:"Publication V3"}]:null);
  const rawRegimes=market.regimes??data.regimes;
  const regimes=Array.isArray(rawRegimes)?rawRegimes.map(x=>[x.asset || "Marché",status(x.regime ?? x.status)]):
    Object.entries(record(rawRegimes)).map(([k,v])=>[k,status(typeof v==="string"?v:v?.regime??v?.label)]);
  replace("regimes",regimes.length?fields(regimes):empty("Aucun régime publié dans ce rapport."));
  replace("health",fields([
    ["Dernière publication",time(data.generated_at??data.as_of)],["Dernière bougie clôturée",time(health.last_bar??market.last_bar??market.as_of??data.as_of)],
    ["Source",health.source??market.source??data.data_source],["État de la collecte",health.state||market.status?status(health.state??market.status):null],
    ["Collecté à",health.collected_at?time(health.collected_at):null],["Bougies",market.bars_count??market.observations],
    ["État d’Alpha",health.alpha?.status?status(health.alpha.status):null],["Dernière bougie Alpha",health.alpha?.last_bar?time(health.alpha.last_bar):null],
    ["Erreur de collecte",typeof health.error==="string"?health.error:null],
    ["Ordres réels",data.real_orders===false?"Désactivés":null]
  ]));
  const entries=Array.isArray(workflows)?workflows:Object.entries(record(workflows)).map(([name,y])=>typeof y==="string"?{name,status:y}:{...record(y),name});
  if(entries.length)replace("workflows",stack(entries.map(w=>{
    const d=detail(String(w.name??w.workflow??"Workflow"),[
      ["État déclaré",status(w.status??w.conclusion??w.state)],["Mis à jour",time(w.updated_at??w.at)],
      ["Exécution",w.publication??w.run_id],["Déclencheur",w.event]
    ]);
    const href=link(w.url);
    if(href){const a=el("a","Ouvrir cette exécution","subnote");a.href=href;d.append(a);}
    return d;
  }),"Aucun état de workflow publié."));
  const decisions=list(data.decisions);
  replace("decisions",table(["Date","Décision","Robot","Motif"],[...decisions].reverse().slice(0,100).map(d=>[
    time(d.as_of??d.at),status(d.type??d.action),d.robot_id??"—",typeof d.reason==="string"?initial(d.reason):"—"
  ]),"Aucune décision enregistrée."),...(decisions.length>100?[el("p","Les 100 décisions les plus récentes sont affichées. Le rapport contient le journal complet.","subnote")]:[]));
}
function validateReport(data) {
  if(data?.schema!==1 || data.paper_only!==true || data.real_orders!==false ||
      !Array.isArray(data.robots) || !Array.isArray(data.generations) || !Array.isArray(data.decisions)){
    throw new Error("Le rapport ne respecte pas le format V3 de simulation.");
  }
}
function render(data, replay={}, legacy={}) {
  validateReport(data);
  $("updated").textContent=publishedTime(data.generated_at);
  replace("lab-activity",fields(labActivity(data,{})));
  countCards(data.robots,data.generations);chart(data.robots,record(replay.replays));ranking(data.robots,data.paper_start_usd_per_robot);promising(data,legacy);generationsView(data.generations,data.robots);presentation(data,legacy);
  researchView(record(data.science??data.research),data.robots,data.research_bench);operationsView(data);
  const manifest=record(data.archive_manifest??data.archives), commit=typeof manifest.source_commit==="string"&&/^[a-f0-9]{7,40}$/.test(manifest.source_commit)?manifest.source_commit:null;
  const archiveSources=list(manifest.sources);
  const files=(Array.isArray(manifest.files)?manifest.files:Object.entries(record(manifest.files)).map(([path,value])=>({...record(value),path})))
    .map(f=>{
      const path=typeof f==="string"?f:f?.path;
      const safe=typeof path==="string"&&/^[A-Za-z0-9_.\/-]+$/.test(path)&&!path.split("/").includes("..");
      const href=typeof f==="object"&&f?f.href??f.url:null;
      return {label:path??f?.label??"Archive",description:typeof f==="object"&&f?f.description??"Source historique":"Source historique",
        href:href??(safe&&commit?`https://github.com/SeikoChillBot/AI-Trading/blob/${commit}/${path}`:null)};
    });
  const archives=Array.isArray(data.archives)?[...data.archives,...archiveSources,...files]:[...archiveSources,...files];
  if(archives.length) {
    const d=el("details",null,"stack-item");d.append(el("summary",`Inventaire et sources conservées (${archives.length})`),stack(archives.map(resource),""));
    replace("archive-manifest",d);
  } else replace("archive-manifest",empty("Les archives historiques restent accessibles par les liens ci-dessus."));
  replace("archived",stack(data.robots.filter(r=>readings(r).stage==="archived" || r.archived_at)
    .map(r=>detail(robotName(r),[["Identifiant",r.id],["Génération",r.generation],["Archivé",time(r.archived_at)],["Motif",r.archive_reason??r.reason]])),
    "Aucun robot V3 archivé dans ce rapport."));
  const health=data.health?.state??data.market?.status??data.data?.status;
  if(["stale","unavailable","error","data_unavailable"].includes(health)){
    $("notice").textContent="La collecte est signalée comme indisponible ou périmée. Le dernier rapport reste visible, mais n’est pas à jour.";
  }else{
    $("notice").hidden=true;
  }
}
function reportRequestOptions() {
  const options={cache:"no-cache"};
  if(typeof globalThis.AbortSignal?.timeout==="function") options.signal=globalThis.AbortSignal.timeout(9000);
  return options;
}
function applyLoadFailure(error) {
  $("updated").textContent="Non renseignée";
  replace("lab-activity",empty("État du labo indisponible : le rapport V3 n’a pas pu être affiché."));
  if($("home-verdict")){
    replace("home-verdict",empty("Le dernier bilan n’est pas disponible."));
    replace("home-progress",empty("Le dernier suivi n’a pas pu être lu."));
  }
  const notice=$("notice");
  notice.hidden=false;
  notice.textContent=error instanceof SyntaxError ? "Le dernier rapport V3 est illisible." :
    error?.name==="TimeoutError" ? "Le rapport V3 n’a pas répondu dans le délai prévu." :
    error?.message || "Le dernier rapport V3 n’a pas pu être lu.";
}
(async () => {
  let data;
  try {
    const response=await fetch("./status.json",reportRequestOptions());
    if(!response.ok)throw new Error("Dernier rapport V3 indisponible (HTTP "+response.status+").");
    data=await response.json();
    validateReport(data);
    renderHome(data);
  } catch(error) {
    applyLoadFailure(error);
    return;
  }
  const optional=async path=>{try{const r=await fetch(path,reportRequestOptions());if(!r.ok)return {};const x=await r.json();return x.paper_only===true&&x.real_orders===false?x:{};}catch{return {};}};
  const optionalFlux=async()=>{try{const r=await fetch("./flux-data.json",reportRequestOptions());return r.ok?record(await r.json()):{};}catch{return {};}};
  const flux=optionalFlux(), capital=optional("./capital.json"), equity=optional("./bourse/status.json");
  const dashboard=Promise.all([optional("./replay.json"),optional("./legacy-summary.json")]).then(([replay,legacy])=>{
    render(data,replay,legacy);
  }).catch(()=>{
    const notice=$("notice");
    notice.hidden=false;
    notice.textContent="Le tableau détaillé n’a pas pu être affiché. Le récapitulatif reste disponible.";
  });
  const extras=Promise.all([flux,capital,equity]);
  await Promise.allSettled([
    extras.then(([stream,budget,bourse])=>renderHome(data,stream,budget,bourse)),
    Promise.all([dashboard,extras]).then(([, [stream]])=>replace("lab-activity",fields(labActivity(data,stream))))
  ]);
})();

function money(n){return finite(n)?fr.format(n)+" $ fictifs":"—";}
function metricsCard(label,value,note,cls=""){
  const x=el("div",null,"metric-tile");x.append(el("small",label),el("strong",value,cls),el("span",note,"subnote"));return x;
}
function historicalRow(r){
  const h=record(r.historical?.holdout),m=record(h.strategy),label=el("strong",robotName(r));label.append(el("small",String(r.id).slice(-8)));
  return [label,dotPct(m.net_pct),dotPct(h.hold?.net_pct),dotPct(h.cash?.net_pct),dotPct(h.stress?.net_pct),pct(m.max_drawdown_pct),money(m.fees_paid),integer(m.closed_trades),el("span",r.historical?.passed===true?"Historique franchi":"Non franchi",r.historical?.passed===true?"tag":"historical-fail")];
}
function presentation(data,legacy){
  const robots=data.robots, active=robots.filter(r=>r.status!=="archived"), unobserved=active.filter(r=>!finite(readings(r).net)).length, hpass=active.filter(r=>r.historical?.passed===true).length;
  const latestLaunch=active.map(r=>r.launched_after).filter(Boolean).sort().at(-1);
  const phase=el("div",null,"phase-main");
  phase.append(el("span",unobserved===active.length?"GÉNÉRATION EN AMORÇAGE":"SUIVI PROSPECTIF EN COURS","phase-label"),el("h2",`${active.length} robots · ${money(data.paper_start_usd_per_robot)} par robot`),el("p",unobserved===active.length?`Les capitaux initiaux sont indépendants. ${unobserved} robots attendent leur première bougie admissible après le ${latestLaunch??"gel"}. Les résultats ci-dessous sont des backtests historiques, pas des gains futurs.`:`${unobserved} robots attendent encore leurs premières mesures. Les résultats historiques et prospectifs restent séparés.`));
  const tags=el("div",null,"phase-tags");tags.append(el("span",`${hpass}/${active.length} filtres historiques franchis`,hpass?"tag":"historical-fail"),el("span",`${robots.filter(r=>r.status==="paper_validated").length} validés prospectivement`,"tag"));phase.append(tags);replace("phase",phase);
  const sorted=[...active].sort((a,b)=>(b.historical?.holdout?.strategy?.net_pct??-Infinity)-(a.historical?.holdout?.strategy?.net_pct??-Infinity));
  replace("historical-ranking",table(["Candidat","Net","Hold","Cash","Frais ×2","Repli max.","Frais","Clôtures","Filtre"],sorted.map(historicalRow),"Aucun backtest historique publié."),el("p","Résultats des périodes hors échantillon gelées lors du lancement. Aucun de ces tests ne démontre à lui seul une rentabilité future.","subnote"));
  const bars=el("div",null,"comparison-bars");const max=Math.max(1,...sorted.flatMap(r=>[Math.abs(r.historical?.holdout?.strategy?.net_pct??0),Math.abs(r.historical?.holdout?.hold?.net_pct??0)]));
  for(const r of sorted){const h=r.historical?.holdout; if(!finite(h?.strategy?.net_pct))continue;const row=el("div",null,"compare-row");const title=el("div",null,"compare-label");title.append(el("strong",robotName(r)),el("small",String(r.id).slice(-6)));const tracks=el("div",null,"compare-tracks");for(const [kind,v] of [["Robot",h.strategy.net_pct],["Hold",h.hold.net_pct]]){const line=el("div",null,"compare-line");const track=el("div",null,"compare-track");const fill=el("i",null,kind==="Hold"?"hold-fill":v<0?"loss-fill":"gain-fill");fill.style.width=`${Math.max(.5,Math.abs(v)/max*100)}%`;track.append(fill);line.append(el("span",kind),track,dotPct(v));tracks.append(line);}row.append(title,tracks);bars.append(row);}
  replace("candidate-overview",el("p","Backtests hors échantillon · barres de magnitude absolue (le signe figure à droite). Cash = 0 %.","subnote"),bars.childElementCount?bars:empty("Aucun historique disponible."));
  const knowledge=record(data.knowledge);const kc=el("div",null,"metric-grid");kc.append(metricsCard("Hypothèses historiques",integer(knowledge.hypotheses_read),"Sources consolidées"),metricsCard("Essais recensés",integer(knowledge.historical_trials_recorded),"Historique de recherche"),metricsCard("Pistes prospectives antérieures",integer(knowledge.historical_forward_tracked),"Archives de recherche"));
  const failures={positive_with_double_costs:"Frais doublés",positive_average_net:"Rendement net positif",enough_closed_trades:"Transactions suffisantes",beats_hold_in_most_folds:"Battre Hold",drawdown_under_20_pct:"Repli sous 20 %"};const tests=Object.entries(record(knowledge.failure_patterns)).filter(([,n])=>finite(n));
  replace("knowledge-summary",kc,table(["Critère historique non franchi","Occurrences"],tests.map(([k,n])=>[failures[k]??initial(k),integer(n)]),"Aucun résumé publié."),el("p","Une même hypothèse peut échouer à plusieurs critères. Il s’agit d’observations, pas de causes établies.","subnote"));
  const groups=list(legacy.groups);
  if(!groups.length){replace("legacy-overview",empty("Bilan archivé indisponible : consulte le tableau historique."));replace("legacy-robots",empty("Données individuelles archivées indisponibles."));return;}
  const tiles=el("div",null,"metric-grid legacy-grid");for(const g of groups){tiles.append(metricsCard(g.name,money(g.capital),`${pct(g.net_pct)} · départ ${money(g.start)} · ${list(g.strategies).length} robots`,g.net_pct<0?"negative":"positive"));}const retained=groups.reduce((n,g)=>n+list(g.strategies).length,0);tiles.append(metricsCard("Robots conservés",integer(retained),"Résultats figés à la migration"));
  replace("legacy-overview",tiles,el("p","Ces montants concernent les anciens portefeuilles. Ils ne s’additionnent pas avec les simulations V3.","subnote"));
  const archiveRows=[];for(const g of groups){archiveRows.push(el("h3",g.name),el("p",`Dernière mesure archivée : ${time(g.date)}`,"subnote"),table(["Stratégie","Actif","Capital","Net","Repli","Frais","Clôtures"],[...list(g.strategies)].sort((a,b)=>b.net_pct-a.net_pct).map(r=>[r.name,r.asset,money(r.capital),dotPct(r.net_pct),pct(r.drawdown_pct),money(r.fees),integer(r.trades)]),"Aucun robot historique publié."));}
  replace("legacy-robots",...archiveRows);
}

function capitalCell(r,start){
  const value=finite(r.equity)?r.equity:(!finite(r.net)?start:null);
  const x=el("span",money(value));
  if(!finite(r.net)&&finite(start))x.append(el("small","Initial · non mesuré"));
  return x;
}
function promising(data,legacy){
  const active=data.robots.filter(r=>r.status!=="archived");
  const continuity=record(data.continuity), tracks=list(continuity.tracks);
  const retained=list(legacy.groups).reduce((n,g)=>n+list(g.strategies).length,0);
  const start=data.paper_start_usd_per_robot;
  const byNet=(a,b)=>b.net-a.net || String(a.id).localeCompare(String(b.id));
  const prospective=active.map(robot=>({robot,...readings(robot),id:robot.id})).filter(r=>finite(r.net)&&r.net>0&&r.days>0).sort(byNet);
  const historical=active.map(robot=>({robot,id:robot.id,results:record(robot.historical?.holdout)}))
    .filter(x=>finite(x.results.strategy?.net_pct)&&x.results.strategy.net_pct>0)
    .sort((a,b)=>b.results.strategy.net_pct-a.results.strategy.net_pct||String(a.id).localeCompare(String(b.id)));
  const positiveTracks=tracks.filter(x=>finite(x.net_pct)&&x.net_pct>0&&x.observed_days>0)
    .map(x=>({...x,net:x.net_pct})).sort(byNet);
  const counts=new Map();
  const signature=x=>JSON.stringify([x.asset,typeof x.started_at==="string"?x.started_at.slice(0,10):null,x.observed_days,x.closed_trades,x.net_pct,x.hold_net_pct,x.orders??null]);
  for(const x of positiveTracks){const sign=signature(x);counts.set(sign,(counts.get(sign)||0)+1);}
  const trackName=x=>{
    const d=el("strong",`${initial(x.logic)} · ${x.asset??"—"}`);
    d.append(el("small",x.id??"—"));
    return d;
  };
  const measure=(n,cap)=>finite(n)?money(n):cap;
  const headers=["Stratégie","Net","Hold","Cash","Frais ×2","Jours","Clôtures","Valeur fictive","Lecture"];
  replace("promising-v3",table(headers,prospective.map(v=>[
    robotName(v.robot),dotPct(v.net),dotPct(v.hold),dotPct(v.cash),dotPct(v.stress),integer(v.days),integer(v.trades),capitalCell(v,start),
    (()=>{const x=el("span",v.eligible?"Validé en simulation":"Non validé","tag");if(!v.eligible){if(v.days<120||v.trades<12)x.append(el("small","Échantillon insuffisant"));if(finite(v.hold)&&v.net<=v.hold)x.append(el("small","Sous Hold"));if(finite(v.stress)&&v.stress<=0)x.append(el("small","Résiste mal aux frais doublés"));}return x;})()
  ]),"Aucun rendement net positif prospectif publié pour la V3."));
  replace("promising-legacy",table(headers,positiveTracks.map(x=>{
    const evaluation=el("span","Positif, non validé");
    if(finite(x.excess_vs_hold_points)&&x.excess_vs_hold_points<0)evaluation.append(el("small","Sous Hold"));
    if(x.observed_days<30||x.closed_trades<10)evaluation.append(el("small","Signal faible · peu de recul"));
    if(counts.get(signature(x))>1)evaluation.append(el("small","Profil de résultats identique à une autre piste"));
    return [trackName(x),dotPct(x.net_pct),dotPct(x.hold_net_pct),dotPct(x.cash_pct??x.cash_net_pct),dotPct(x.stress_pct??x.double_fee_net_pct),
      integer(x.observed_days),integer(x.closed_trades),measure(x.value_usd,"—"),evaluation];
  }),"Aucun rendement net positif prospectif antérieur publié."),
    el("p","Les profils identiques peuvent correspondre aux mêmes signaux. Ne pas les compter comme des confirmations indépendantes. Les tirets indiquent une donnée non publiée.","subnote"));
  replace("promising-historical",table(["Candidat","Net historique","Hold","Cash","Frais ×2","Clôtures","Filtre historique"],historical.map(({robot,results:h})=>[
    robotName(robot),dotPct(h.strategy.net_pct),dotPct(h.hold?.net_pct),dotPct(h.cash?.net_pct),dotPct(h.stress?.net_pct),
    integer(h.strategy.closed_trades),robot.historical.passed===true?"Franchi":"Non franchi"
  ]),"Aucun backtest V3 hors échantillon positif publié."),el("p","Le filtre historique ne vaut pas validation prospective, même si le rendement historique est positif.","subnote"));
  replace("protected-tracks",table(["Piste","Source","Depuis","Jours","Clôtures","Départ fictif","Valeur fictive","Net","Hold","Repli"],tracks.map(x=>[
    trackName(x),status(x.source),time(x.started_at),integer(x.observed_days),integer(x.closed_trades),money(x.initial_usd),money(x.value_usd),dotPct(x.net_pct),dotPct(x.hold_net_pct),pct(x.max_drawdown_pct)
  ]),"Aucun rapport de continuité publié."),el("p",continuity.updated_at?`Données de recherche au ${time(continuity.updated_at)}. Ces pistes ne sont pas les anciens portefeuilles archivés.`:"Les pistes de recherche et les portefeuilles archivés restent séparés.","subnote"));
  const grid=el("div",null,"metric-grid");
  const measured=active.filter(r=>finite(readings(r).net)).length;
  grid.append(
    metricsCard("Candidats V3",integer(active.length),`Nouveaux robots · départ de ${money(start)} par robot. ${measured} avec mesures prospectives.`),
    metricsCard("Pistes antérieures protégées",tracks.length?integer(continuity.count??tracks.length):"—","Essais prospectifs conservés, indépendants du capital V3"),
    metricsCard("Anciens portefeuilles archivés",retained?integer(retained):"—","Robots historiques et témoins, résultats figés")
  );
  const a=el("a","Voir les pistes prometteuses →","action-link");a.href="#pistes";
  replace("cohorts",grid,el("p","Chaque robot a un capital simulé indépendant. Avant la première mesure, la valeur affichée est son capital de départ, pas un rendement observé.","subnote"),a);
}
