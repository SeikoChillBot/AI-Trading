"use strict";

function add(parent, kind, value) {
  const node=document.createElement(kind);
  node.textContent=value;
  parent.append(node);
  return node;
}
const fmt=new Intl.NumberFormat("fr-FR",{maximumFractionDigits:2});
const pct=x=>typeof x==="number"?fmt.format(x)+" %":"—";
const labels={SPY:"ETF S&P 500",QQQ:"ETF Nasdaq-100",IWM:"ETF petites capitalisations",
  XLF:"ETF secteur financier",AAPL:"Action Apple",MSFT:"Action Microsoft"};
const families={trend:"Tendance",momentum:"Momentum",breakout:"Cassure"};
const statuses={observing:"En observation",coverage_paused:"Pause · suivi interrompu",
  provisional:"En validation",paper_validated:"Validé dans le simulateur"};
function values(card, m) {
  const dl=add(card,"dl","");
  for (const [k,v] of [["Net",pct(m.net_pct)],["Hold du même actif",pct(m.hold_pct)],
    ["Cash",pct(m.cash_pct)],["Net frais doublés",pct(m.stress_pct)],
    ["Repli maximal",pct(m.drawdown_pct)],["Repli frais doublés",pct(m.stress_drawdown_pct)],["Allers-retours clos",m.closed_trades ?? "—"]]) {
    add(dl,"dt",k);add(dl,"dd",String(v));
  }
}
async function run() {
  const line=document.getElementById("status");
  try {
    const response=await fetch("status.json",{cache:"no-cache"});
    if (!response.ok) throw new Error("rapport en attente");
    const report=await response.json();
    if (report.paper_only!==true || report.real_orders!==false || !Array.isArray(report.robots))
      throw new Error("rapport non reconnu");
    line.textContent=(report.status==="published"?"Collecte vérifiée":report.status==="source_not_configured"?"Flux autorisé non configuré":"Collecte indisponible")
      +(report.last_session?" · dernière séance conservée : "+report.last_session:" · aucune séance publiée")
      +" · "+report.robots.length+" robot(s) fictif(s).";
    if(report.gaps?.length) line.textContent+=" Séances manquées : "+report.gaps.join(", ")+".";
    const grid=document.getElementById("robots");
    for (const r of report.robots) {
      const row=add(grid,"article",""); row.className="panel stock-card";
      add(row,"h2",r.spec.asset+" · "+(labels[r.spec.asset]??r.spec.asset));
      add(row,"p",(families[r.spec.family]??r.spec.family)+" · "+r.spec.lookback+" séances · "+(statuses[r.status]??r.status));
      add(row,"h3","Prospectif");
      const history=Array.isArray(r.history)?r.history:[];
      if(history.length) {add(row,"p",history.length+" séance(s) enregistrée(s)."); values(row,history.at(-1));}
      else add(row,"p","Pas encore de résultat depuis le lancement.");
      add(row,"h3","Holdout historique · diagnostic");
      if(r.historical?.holdout){values(row,r.historical.holdout);add(row,"small",r.historical.passed?
      "Filtre historique réussi. Pas une preuve prospective.":"Filtre historique non réussi.");}
    }
  } catch {
    line.textContent="Le rapport bourse n’est pas encore accessible. Aucune valeur n’est inventée.";
  }
}
run();
