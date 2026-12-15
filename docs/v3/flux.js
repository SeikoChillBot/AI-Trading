"use strict";

const status = document.getElementById("status");
const assets = document.getElementById("assets");
const money = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const fmt = new Intl.DateTimeFormat("fr-FR", { dateStyle: "short", timeStyle: "short", timeZone: "UTC" });
const date = value => fmt.format(new Date(value)) + " UTC";
const usd = value => Number.isFinite(value) ? money.format(value) : "indisponible";

function add(parent, tag, content) {
  const block = document.createElement(tag);
  block.textContent = content;
  parent.append(block);
}
async function load() {
  const r = await fetch("./flux-data.json", { cache: "no-store" });
  if (!r.ok) throw new Error("rapport indisponible");
  const report = await r.json();
  if (report.schema !== 1 || report.source !== "Kraken Spot" || report.scope !== "market_observation_only" || !report.assets) throw new Error("rapport invalide");
  const stale = Date.now() - new Date(report.window_end).valueOf() > 45 * 60 * 1000;
  status.textContent = "Fenêtre : " + date(report.window_start) + " → " + date(report.window_end) +
    " • Relevé terminé le " + date(report.collected_through) + (stale ? " • Données anciennes." : "");
  for (const symbol of ["BTC","ETH","SOL"]) {
    const row = report.assets[symbol];
    if (!row?.volume || !row?.prints) continue;
    const card = document.createElement("article");
    add(card, "h3", symbol + " / USD");
    add(card, "p", "Volume estimé : " + usd(row.volume.dollar_volume));
    const ratio = row.volume.ratio;
    add(card, "p", row.volume.status === "unavailable" ? "Bougie clôturée indisponible." :
      row.volume.status === "baseline_insufficient" ? "Historique insuffisant pour tester une anomalie." :
        Number.isFinite(ratio) ? (row.volume.unusual ? "Volume inhabituel : " : "Volume : ") + ratio.toFixed(2) + "× la médiane." :
          "Écart à la médiane indisponible.");
    const p = row.prints;
    add(card, "p", p.status === "observed" ? "Échanges couverts sur le créneau." :
      p.status === "partial" ? "Couverture partielle jusqu'au " + date(p.coverage_to) + "." : "Échanges indisponibles.");
    if (Number.isInteger(p.large_prints_100k_usd)) {
      add(card, "p", (p.status === "partial" ? "Au moins " : "") + p.large_prints_100k_usd + " grand(s) échange(s) observé(s) • plus gros observé : " + usd(p.largest_print_usd));
    }
    assets.append(card);
  }
}
load().catch(() => { status.textContent = "Aucun rapport lisible pour l'instant. Vérifiez la prochaine collecte."; });
