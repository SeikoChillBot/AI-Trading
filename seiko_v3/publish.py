"""V3 publication boundary: frozen legacy references, validated closed data, paper only.

No network on import. The only network source used by collection is public Kraken OHLC.
An incomplete or revised market snapshot never advances the V3 roster.
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from project_alpha.autopilot import collect, validate

ROOT = Path(__file__).resolve().parents[1]
STORE = Path('state/seiko_v3')
PUBLIC = Path('docs/v3')
REPO = 'https://github.com/SeikoChillBot/AI-Trading'


def utcnow():
    return datetime.now(timezone.utc)


def read(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
        f.write(payload)
        tmp = Path(f.name)
    tmp.replace(path)


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def freeze_archive(root):
    """Record immutable Git blob references, no duplicated or deleted raw histories."""
    path = root / STORE / 'legacy_archive.json'
    old = read(path)
    if old is not None:
        return old
    head = git(root, 'rev-parse', 'HEAD')
    entries = []
    for line in git(root, 'ls-tree', '-r', '-l', 'HEAD', 'reports', 'state', 'project_alpha/data', 'docs/index.html', 'docs/alpha').splitlines():
        meta, name = line.split('\t', 1)
        mode, kind, oid, size = meta.split()
        if kind != 'blob' or mode not in ('100644', '100755') or name.startswith('state/seiko_v3/'):
            continue
        entries.append({'path': name, 'git_blob': oid, 'bytes': int(size), 'url': f'{REPO}/blob/{head}/{name}'})
    if not any(x['path'] == 'reports/realistic_history.csv' for x in entries):
        raise ValueError('legacy realistic history missing')
    if not any(x['path'] == 'reports/multi_asset_micro_history.csv' for x in entries):
        raise ValueError('legacy multi-asset history missing')
    result = {'schema': 1, 'source_commit': head, 'frozen_at': utcnow().isoformat(),
              'status': 'archived_read_only', 'files': entries,
              'legacy_dashboard': '../legacy.html', 'alpha_dashboard': '../alpha/',
              'note': 'V1/V2, recherche et Alpha conservés dans Git, sans réinitialisation. Alpha reste un protocole indépendant.'}
    write(path, result)
    return result


def collect_daily(root, *, get=collect, now=None):
    now = now or utcnow()
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    path = root / STORE / 'bars.json'
    previous = read(path) or read(root / 'project_alpha/data/bars.json') or {}
    if set(previous) != {'BTC','ETH','SOL'}:
        raise ValueError('missing market assets')
    for bars in previous.values():
        validate(bars)
    if all(bars[-1][0] == yesterday for bars in previous.values()):
        data = previous
    else:
        data = get(previous)
    if set(data) != set(previous):
        raise ValueError('incomplete market snapshot')
    for asset, bars in data.items():
        validate(bars)
        if bars[-1][0] != yesterday:
            raise ValueError('stale market snapshot')
        observed = {r[0]:r[1:] for r in bars}
        if any(observed.get(row[0]) != row[1:] for row in previous[asset]):
            raise ValueError('historical market revisions or missing history')
    write(path, data)
    return data


def refresh_gemini_context(root, bars, now=None):
    """Refresh legacy walk-forward evidence for the existing capped Gemini request.
    Raw V3 bars are already validated; no second market HTTP request.
    """
    from research import walkforward
    now = now or utcnow()
    def source(symbol, _now):
        return [{'t': int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp()),
                 'open': float(o), 'close': float(c)} for d,o,c in bars[symbol[:-3]]]
    result, market = walkforward.build(now, source)
    write(root / 'reports/challenger_walkforward.json', result)
    write(root / 'reports/challenger_candles.json', market)


def health(root, bars=None, error=None):
    alpha = read(root / 'docs/alpha/status.json', {})
    run = os.getenv('GITHUB_RUN_ID', '')
    return {'state': 'data_unavailable' if error else 'collected',
            'source': 'Kraken, bougies journalières UTC clôturées',
            'collected_at': utcnow().isoformat(), 'last_bar': min(rows[-1][0] for rows in bars.values()) if bars else None,
            'workflow': {'run_id': run or None, 'url': f'{REPO}/actions/runs/{run}' if run.isdecimal() else f'{REPO}/actions',
                         'event': os.getenv('GITHUB_EVENT_NAME', 'local'), 'state': 'publication préparée' if not error else 'collecte suspendue'},
            'alpha': {'status': alpha.get('status'), 'last_bar':alpha.get('last_bar')},
            'error': error}


def build(root, *, bars=None, now=None):
    from seiko_v3.lifecycle import cycle, load_state, save_state, public_report
    from seiko_v3.science import proposal_memory, research_cycle
    now = now or utcnow()
    archive = freeze_archive(root)
    path = root / STORE / 'roster.json'
    previous = load_state(path)
    bars = bars or read(root / STORE / 'bars.json')
    if not bars:
        raise ValueError('no market evidence')
    proposals = read(root / 'reports/ai_research_proposals.json', {})
    status = read(root / 'reports/ai_research_status.json', {})
    previous_ids = proposal_memory(previous or {})
    # Research proposals act only as bounded data. The roster independently tests them.
    science = research_cycle(proposals, status, (previous or {}).get('robots', []), now=now, previous_ids=previous_ids)
    state = cycle(root, bars, state=previous, research=science, launched_on=now.date().isoformat())
    report = public_report(state)
    if report.get('real_orders') is not False or report.get('mode') != 'paper_only':
        raise ValueError('paper safety gate')
    from seiko_v3.engine import MarketData
    market = MarketData(bars)
    # The last classification uses prior closes, not the current day open/close in advance.
    report["market"] = {"regimes": {asset: market.regimes((asset,))[-1] for asset in sorted(bars)},
                        "bars_count": len(market.dates), "as_of":market.dates[-1]}
    science = research_cycle(proposals, status, state.get("robots", []), now=now, previous_ids=previous_ids)
    report.update(science=science, health=health(root,bars), generated_at=now.isoformat())
    report['legacy_groups'] = report.get('archives', [])
    report['archives'] = archive
    from seiko_v3.continuity import cycle as continuity_cycle, public_report as continuity_report
    continuity_path = root / STORE / 'continuity.json'
    continuity = continuity_cycle(root, archive, bars, read(continuity_path), now=now)
    report['continuity'] = continuity_report(continuity)
    # Pre-serialize before publishing. A crash before status publication is safely retryable; Git commits
    # the complete state and public output together, and no older state is reset.
    json.dumps(report, allow_nan=False); json.dumps(state, allow_nan=False)
    save_state(path,state)
    write(continuity_path, continuity)
    write(root / PUBLIC / 'status.json',report)
    write(root / PUBLIC / 'archive.json',archive)
    from seiko_v3.dashboard_data import historical_replays, legacy_snapshot
    write(root / PUBLIC / 'replay.json', historical_replays(bars, state['robots']))
    if not (root / PUBLIC / 'legacy-summary.json').exists():
        write(root / PUBLIC / 'legacy-summary.json', legacy_snapshot(root, archive))
    return root / PUBLIC / 'status.json'


def mark_failure(root, exc):
    path = root / PUBLIC / 'status.json'
    old = read(path, {'schema':1,'mode':'paper_only','paper_only':True,'real_orders':False,'robots':[],'generations':[],'decisions':[]})
    old['health'] = health(root, error=type(exc).__name__)
    write(path, old)


def install_entry(root):
    """Retain full legacy dashboard at same directory level for relative assets."""
    docs = root / 'docs'
    legacy = docs / 'legacy.html'
    if not legacy.exists():
        original = docs / 'index.html'
        if original.stat().st_size < 1000:
            raise ValueError('legacy dashboard missing')
        legacy.write_bytes(original.read_bytes())
    (docs / 'index.html').write_text('''<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Seiko Lab V3</title><meta http-equiv="refresh" content="0;url=./v3/"><body style="background:#0b141a;color:#a6f6d2;font-family:system-ui"><a style="color:inherit" href="./v3/">Ouvrir Seiko Lab V3</a> · <a style="color:inherit" href="./legacy.html">Archives historiques</a></body></html>\n''', encoding='utf-8')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--prepare',action='store_true')
    parser.add_argument('--publish',action='store_true')
    parser.add_argument('--install-entry',action='store_true')
    args=parser.parse_args()
    try:
        if args.prepare:
            freeze_archive(ROOT)
            refresh_gemini_context(ROOT, collect_daily(ROOT))
        elif args.install_entry:
            install_entry(ROOT)
        else:
            build(ROOT)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
        mark_failure(ROOT,exc)
        raise

if __name__ == '__main__':
    main()
