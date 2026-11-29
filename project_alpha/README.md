# Project Alpha — Seiko Lab

Independent paper research. The existing lab, its portfolios, reports and historical knowledge are untouched.
No broker integration, no leverage, no real money. A positive historical result is not evidence of future profit.

## Operation
- Daily closed UTC BTC/ETH/SOL OHLC from Kraken, minimum 600 days. Historical revisions, gaps, stale or invalid prices stop the cycle instead of inventing data.
- Separate immutable-source archive in project_alpha/data/bars.json, campaign journal in state.json, public status in docs/alpha/status.json.
- Weekly refresh when no candidate survives; 90-day frozen prospective observation when a candidate survives. No candidate earns approval solely from historical evidence.
- Four low-turnover signal families and relative-strength rotation; weekly decisions use the previous close and next daily open. No forced closing trade at a reporting boundary. Cash is allowed.
- Combined modeled one-way fee/spread/slippage cost 80 bps, doubled for stress. This assumption is deliberately conservative but not verified execution costs.
- At most 50% initial allocation per individual holding (one-third for multi-asset rotation); simulated drawdown stop at 15% requests liquidation at the next open, not a guaranteed loss limit.
- Cash and allocation-matched buy-and-hold benchmarks; 90 new daily observations, 5 completed exits, net outperformance, stress profit, Sharpe >1, profit factor >1.5, drawdown <15%, moving-block bootstrap lower bound adjusted for tested forward candidates. Statistical power remains limited and bootstrap assumptions need independent review.
- Existing Gemini review can contribute a bounded locally compiled hypothesis, not arbitrary code or direct orders. If missing or stale, deterministic research continues. No extra GPT/Gemini call or secret. It does not represent a continuously running ChatGPT instance.
- Legacy knowledge and failure counts are imported with source hashes. This is prior evidence, not blind validation. Historical screening is exploratory, including the last split.
- Status is published by the dedicated GitHub workflow on main, daily at 06:27 UTC and scoped code changes. Cron scheduling is best effort. It shares the old workflow's publication lock; no changes to old robot state.
- No app notification or Discord webhook. GitHub account-level workflow notifications are outside this implementation.

## Commands
From the repository root, Python 3.12:
```sh
python -m unittest project_alpha.test_alpha -v
python -m project_alpha.autopilot
```
The second command requires internet and the historical memory files. It only writes Alpha paths; no real orders.
The web dashboard lives at docs/alpha/index.html. If Pages is deployed from main /docs, its URL is /AI-Trading/alpha/.
The dashboard fetches latest public JSON from main so report updates do not rely on repeated Pages rebuilds. Before a first real data publication it displays missing data, not synthetic returns.

## Limitations
Initial universe is three crypto assets, not global equities/FX; no intraday market-depth data, lending or transaction-size validation. Fixed finite strategy grammar and deterministic advisor, not unrestricted multi-agent AI or automatic code editing. Actual data collection, CI, and Pages deployment must be verified independently. Prospective qualification may never occur. This system is not ready for live investment.
