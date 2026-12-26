# Seiko Trading Lab — laboratoire de trading fictif

**36 robots expérimentaux**, chacun doté de 20 USD fictifs au démarrage : 18 stratégies crypto et 18 stratégies multi-actifs. Deux expériences indépendantes, aux cours et historiques distincts. Aucune transaction réelle, aucun courtier connecté, aucune garantie de rendement.

Le tableau de bord présente les **montants fictifs réellement détenus par robot** (liquidités, unités, valeur estimée), leur courbe historique filtrable, et la fraîcheur des dernières publications. Le **radar de gros transferts** échantillonne USDC/USDT sur Ethereum et suit jusqu'à quatre adresses publiques détectées ; cela ne prouve ni l'identité d'une baleine ni un achat/une vente. Gemini est une analyse externe facultative, dont chaque réponse est distinguée des statistiques automatiques.

> Les anciennes sections ci-dessous décrivent en détail la première expérience historique V1 crypto. Les rapports actuels V2 et multi-actifs ne sont pas interchangeables.

**[Ouvrir le tableau de bord](https://seikochillbot.github.io/AI-Trading/)** · [Résultats bruts](reports/latest.csv) · [Historique](reports/history.csv) · [Plan V2](V2_PLAN.md)

## Comprendre les robots

Chaque nom commence par la crypto suivie de sa stratégie : `btc_` = Bitcoin, `eth_` = Ethereum, `sol_` = Solana. Plusieurs robots testent la même stratégie sur des actifs différents pour comparer les résultats.

| Robot | Technique | Quand il achète | Quand il vend |
|---|---|---|---|
| btc_hold | Conservation BTC | Dès qu'il n'a pas de BTC | Ne revend pas |
| eth_hold | Conservation ETH | Dès qu'il n'a pas d'ETH | Ne revend pas |
| sol_hold | Conservation SOL | Dès qu'il n'a pas de SOL | Ne revend pas |
| btc_momentum | Tendance BTC | Prix > moyenne 20 bougies de 0,3 % | Prix < moyenne de 0,3 % |
| eth_momentum | Tendance ETH | Même règle, sur ETH | Même règle, sur ETH |
| sol_momentum | Tendance SOL | Même règle, sur SOL | Même règle, sur SOL |
| btc_reversion | Rebond BTC | Prix 1 % sous moyenne 20 bougies | Prix 0,5 % au-dessus de la moyenne |
| eth_reversion | Rebond ETH | Même règle, sur ETH | Même règle, sur ETH |
| sol_reversion | Rebond SOL | Même règle, sur SOL | Même règle, sur SOL |
| btc_breakout | Cassure BTC | Prix dépasse les 20 clôtures précédentes | Prix sous les 10 clôtures précédentes |
| btc_rsi | RSI BTC | RSI 14 sous 35 (survente) | RSI 14 au-dessus de 60 |
| eth_ema_cross | EMA ETH | EMA 9 > EMA 21 de 0,1 % | EMA 9 < EMA 21 |
| sol_bollinger, btc_scalp_momentum, eth_scalp_trailing, sol_scalp_microtrend, btc_scalp_conservative | Bollinger SOL | Prix sous moyenne 20 moins 2 écarts-types | Prix au-dessus de la moyenne |
| btc_volatility | Cassure volatile BTC | Nouveau sommet 20 bougies et amplitude récente > 1 % | Prix sous moyenne 20 |
| btc_scalp_momentum | Scalping momentum BTC | Hausse courte > 0,4 % et tendance positive | Recul de 0,4 % depuis le sommet suivi |
| eth_scalp_trailing | Scalping trailing ETH | Hausse courte > 0,5 % et tendance positive | Recul de 0,6 % depuis le sommet suivi |
| sol_scalp_microtrend | Scalping microtendance SOL | Trois clôtures haussières et prix > moyenne | Recul de 0,5 % depuis sommet ou perte de tendance |
| btc_scalp_conservative | Scalping sélectif BTC | Hausse courte > 0,8 % et tendance positive | Recul de 0,8 % depuis le sommet suivi |

### Petit lexique

- **Hold** : acheter et conserver ; sert de point de comparaison.
- **Momentum** : suivre une tendance déjà engagée.
- **Reversion** : chercher un retour vers la moyenne après une baisse.
- **Breakout** : miser sur une cassure au-dessus des prix récents.
- **RSI** : indicateur de force des mouvements récents ; « survente » ne signifie pas rebond garanti.
- **EMA** : moyenne mobile donnant plus de poids aux prix récents.
- **Bollinger** : bandes statistiques autour d'une moyenne.
- **Volatility** : filtre de variation des prix ; plus de mouvement ne signifie pas plus de rentabilité.

## Expérience multi-durées (28 octobre 2026)

Les robots utilisent désormais des bougies clôturées de durées différentes :

| Durée | Robots |
|---|---|
| 5 minutes | btc_momentum, sol_momentum, btc_reversion, sol_reversion, btc_rsi, sol_bollinger |
| 15 minutes | eth_momentum, eth_reversion, btc_breakout, eth_ema_cross |
| 60 minutes | btc_hold, eth_hold, sol_hold, btc_volatility |

Le champ `timeframe_min` dans `reports/latest.csv` indique la durée de chaque robot. Le capital et l'historique antérieurs sont conservés : les rendements cumulés ne permettent donc pas d'attribuer un gain à la nouvelle durée seule. Il faut comparer les évolutions après la date du changement, puis effectuer un backtest indépendant. Les robots Hold servent de références et ne tradent pas plus fréquemment.

## Comment lire les résultats ?

- **Capital** : argent fictif restant + valeur de la crypto détenue.
- **Gain/perte** : différence avec les 20 USD initiaux.
- **Opérations** : achats et ventes ; un achat seul ne représente pas un gain.
- **Meilleur robot** : classement provisoire, pas une preuve de sécurité.
- **Frais** : 0,1 % simulé par achat ou vente, soit environ 0,2 % par aller-retour, avant spread et slippage.

## Fonctionnement et limites

GitHub Actions est programmé pour tenter une exécution toutes les 5 minutes environ (sans garantie de déclenchement ponctuel). Le bot récupère des bougies Kraken BTC/USD, ETH/USD et SOL/USD, et sauvegarde les résultats dans `state/portfolios.json` et `reports/`. Les noms internes `BTCUSDT` etc. sont hérités d'une ancienne version : les prix utilisés sont **USD**, pas USDT ni EUR.

La simulation utilise le prix de clôture de la bougie déclenchant le signal pour simuler son exécution, ce qui est optimiste. Elle ne prend pas en compte le spread, le slippage, la liquidité, les tailles minimales réelles ni la fiscalité. Le classement ne doit pas servir de base à un investissement réel. Les nouveaux robots commencent leur historique lors de leur première exécution ; comparer leur performance depuis le lancement initial de la V1 exige de tenir compte des dates de départ différentes.

## Publication du site

GitHub Pages : **Deploy from a branch → main → /docs**. Le workflow copie le tableau de bord généré dans `docs/index.html`. Après une exécution réussie et le déploiement Pages, rafraîchir le site pour voir les nouveaux résultats.

## Prochaines améliorations

Journal des transactions, suivi du risque et des pertes maximales, backtesting, simulation d'exécution sur la bougie suivante, comparaison hors échantillon et V2 indépendante. Voir [V2_PLAN.md](V2_PLAN.md).

## Limites spécifiques au scalping

Les quatre scalpers utilisent uniquement les clôtures de bougies de 5 minutes, pas des cotations à la seconde. Les trailing stops ne sont donc pas des ordres natifs garantis : ils sont évalués au passage du workflow et peuvent réagir en retard. Les prix de clôture des signaux sont utilisés comme prix d'exécution fictifs, ce qui est optimiste. Les 18 robots restent en simulation, sans connexion à un compte de trading.

## Seiko Lab V3 — campagnes scientifiques séparées

Le moteur `seiko_v3` est exclusivement fictif : aucune clé de courtier, aucun ordre réel, aucun capital réel. La première génération utilise uniquement les séries quotidiennes UTC clôturées BTC, ETH et SOL réellement disponibles ; les anciennes séries crypto et multi-actifs restent distinctes et archivées, avec leurs historiques complets. Project Alpha conserve son protocole séparé. Les métriques historiques, même hors échantillon, ne constituent pas une preuve prospective. Les nouvelles règles sont figées avant leur première observation, avec frais, stress des frais x2, benchmarks Hold/Cash, suivi des jours manquants, généalogie et journal des décisions.

L'ancienne génération est figée par défaut : `simulate.yml` reste disponible en déclenchement manuel pour un rollback explicite, et `research.yml` exécute le moteur V3 (cadence préexistante et cache Gemini) au lieu de changer les anciens robots. Le premier cycle V3 réussi préserve le tableau original sous `docs/legacy.html` et redirige l'accueil vers `docs/v3/`. Les archives immuables sont référencées par SHA dans `state/seiko_v3/legacy_archive.json` et publiées dans `docs/v3/archive.json`. Les fichiers historiques restent sur Git, sans réinitialisation.

**Rollback** : désactiver la publication V3 en définissant la variable de dépôt `SEIKO_LEGACY_RESUME=1`, puis déclencher manuellement `Paper trading` ou `Seiko research` pour republier le tableau legacy. Les fichiers V3 et leur historique sont conservés. Ne jamais réinitialiser `main`, forcer un push ou rejouer rétroactivement des transactions V3 manquées. Pour un rollback durable de code, créer une PR de revert de code uniquement en préservant les commits et données générés. Les tests de V3 s'exécutent hors ligne : `python -m unittest discover -s tests -p 'test_seiko_v3*.py' -v`.

### Continuité des pistes et capacité V3

La cohorte V3 peut accueillir 30 robots indépendants (objectif 15 améliorations, 9 combinaisons, 6 explorations). Les 10 premiers restent intacts ; l'extension privilégie la diversité des actifs/familles et les signaux actifs sur la période de conception **avant** le holdout. Les filtres de validation prospective ne changent pas.

Les 36 pistes prospectives de recherche antérieures étaient distinctes des 36 anciens portefeuilles. Elles sont reprises exactement depuis le registre archivé `state/strategy_forward_positions.json` (empreinte Git vérifiée), sous `state/seiko_v3/continuity.json`. Les nouvelles observations sont ajoutées avec le protocole originel ; aucune session manquée n'est rattrapée rétroactivement. Leurs capitaux de 20 USD, compteurs, règles et témoins restent distincts des 1 000 USD par candidat V3. Les frais doublés ne sont pas démontrés pour ce registre, et aucune qualification V3 n'en est dérivée. L'onglet Pistes prometteuses distingue résultat positif préliminaire, Hold/Cash, fragilité de l'échantillon et validation. Gemini reçoit un résumé chiffré borné des deux cohortes sans appel supplémentaire.

### Volet Bourse (paper-only)

[Ouvrir les actions et ETF US](https://seikochillbot.github.io/AI-Trading/v3/bourse/).
Cohorte séparée prévue : SPY, QQQ, IWM, XLF, AAPL et MSFT ; capital fictif distinct. Statistiques historiques et prospectives non comparables à de vrais ordres. Aucun client de courtage, aucune API payante et aucun appel Gemini ajouté.

Collecte via l’[API officielle Alpaca Market Data](https://docs.alpaca.markets/us/reference/stockbars), plan Basic IEX ($0), barres USD ajustées `all` (splits, dividendes, spin-offs), calendrier XNYS. IEX seul n’est pas le cours consolidé ni un prix d’enchère. Aucune cotation ou série de rendements de marché n’est versionnée : seules des statistiques de simulation et des empreintes SHA-256 sont conservées. Les 181 séances chevauchantes sont vérifiées par empreintes de ratios quantifiés (grille à 2,5 points de base, décalages pour tolérer l’arrondi) et toute révision significative suspend le calcul. Une séance manquée n’est pas rejouée rétroactivement.

**Activation volontaire :** dans GitHub Settings → Secrets and variables → Actions, ajouter les secrets de données `SEIKO_EQUITIES_APCA_KEY_ID` et `SEIKO_EQUITIES_APCA_SECRET_KEY` sans les publier ni les envoyer en conversation. N’activer `SEIKO_EQUITIES_PUBLIC_RESULTS=1` qu’une fois les droits de publication des statistiques agrégées confirmés pour ce projet public. Sans ces trois éléments, aucun appel n’est fait et la page affiche un flux non configuré. Après activation, lancer le workflow « Seiko Lab – Bourse papier » sur main. Supprimer la variable suspend toute nouvelle collecte ; aucun état d’un robot existant n’est effacé.

### Sources prospectives et supervision après migration V3

- `docs/v3/status.json` : suivi V3 courant et bloc `continuity.tracks` des 36 pistes de recherche héritées. Lire `as_of` pour la dernière observation et `generated_at` pour la publication ; `continuity.source_updated_at` désigne uniquement le checkpoint figé.
- `docs/v3/capital.json`, `docs/alpha/status.json`, `docs/v3/flux-data.json` : périmètres indépendants, avec leur propre fraîcheur. Une page publiée ou un workflow réussi n'atteste pas à lui seul d'une nouvelle observation.
- `reports/strategy_forward.json`, `reports/research_director.json`, `reports/system_health.json` : instantanés legacy, explicitement archivés à la migration. Ne pas les régénérer en mode V3 ni relancer la simulation legacy pour les rafraîchir.
- `reports/gpt_supervision_latest.md` : dernier audit indépendant daté de GPT ; à distinguer du statut Gemini `reports/ai_research_status.json` et du cache. Les contrôles doivent confronter la date du bilan, les données actives et les Actions ; préserver l'historique Git.
- Après une course de publication V3, la même observation déjà calculée peut être republiée sans nouvelle collecte ni appel IA, seulement si les changements concurrents sont indépendants. Toute concurrence sur l'état, Alpha, le code ou un chemin inconnu impose un arrêt sûr (aucun force push).
