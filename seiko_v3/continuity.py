"""Continue the frozen V2 research trials in an independent paper-only cohort.

The 36 old *portfolio robots* stay archived. This module continues research trials
with their original rule, capital, shares, dates and benchmark. Never resets a
trial, fills a missing day retroactively, changes a legacy source file, or claims
V3 qualification from a legacy run.
"""
from __future__ import annotations
import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
from research import strategy_foundry as foundry
from research.strategy_forward import advance, CAPITAL

SOURCE = 'state/strategy_forward_positions.json'


def _blob_hash(raw):
    return hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()


def _read_original(root, archive):
    raw=(Path(root)/SOURCE).read_bytes()
    entry=next((x for x in archive['files'] if x['path']==SOURCE),None)
    if entry is None or entry['git_blob']!=_blob_hash(raw):
        raise ValueError('legacy checkpoint differs from frozen archive')
    data=json.loads(raw)
    if data['schema']!=1 or data.get('real_orders') is not False or len(data['tracks'])!=36:
        raise ValueError('invalid frozen legacy research roster')
    return data


def _point(track):
    return {'as_of':datetime.fromtimestamp(track['last_t'],timezone.utc).date().isoformat(),
            'observed_days':track['observed_days'],'closed_trades':track['closed_trades'],
            'orders':track['orders'],'value_usd':track.get('value_usd',CAPITAL),
            'net_pct':track.get('net_pct',0),'hold_net_pct':track.get('hold_net_pct'),
            'max_drawdown_pct':track['max_drawdown_pct']}


def cycle(root, archive, bars, previous=None, *, now=None):
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None: raise ValueError('UTC reference required')
    latest=(now.date()-timedelta(days=1)).isoformat()
    data={a+'USD':[{'t':int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp()),'open':o,'close':c} for d,o,c in rows[-1500:]] for a,rows in bars.items()}
    for asset,rows in data.items():
        foundry.validate_bars(rows,now)
        if datetime.fromtimestamp(rows[-1]['t'],timezone.utc).date().isoformat()!=latest:
            raise ValueError('legacy continuity requires fresh closed daily data')
    original=_read_original(root,archive)
    if previous is None:
        current={'schema':1,'paper_only':True,'real_orders':False,'source_commit':archive['source_commit'],
                 'source_updated_at':original['updated_at'],'tracks':deepcopy(original['tracks']),
                 'history':{k:[_point(r)] for k,r in original['tracks'].items()},'archived':deepcopy(original['archived'])}
    else:
        current=deepcopy(previous)
        if current.get('schema')!=1 or current.get('paper_only') is not True or current.get('real_orders') is not False or current.get('source_commit')!=archive['source_commit']:
            raise ValueError('continuity state provenance mismatch')
        if set(current['tracks'])!=set(original['tracks']) or set(current['history'])!=set(original['tracks']) or current['archived']!=original['archived']:
            raise ValueError('continuity roster/archive changed')
    for k,rec in current['tracks'].items():
        baseline=original['tracks'][k]
        if rec['id']!=k or foundry.identifier(foundry.normalise(rec['spec']))!=k or rec['spec']!=baseline['spec'] or rec['started_at']!=baseline['started_at']:
            raise ValueError('frozen strategy identity changed')
        hist=current['history'][k]
        if not hist or hist[0]!=_point(baseline) or hist[-1]!=_point(rec):
            raise ValueError('legacy research history mismatch')
        days=[p['as_of'] for p in hist]
        if days!=sorted(set(days)) or rec['observed_days']<baseline['observed_days']:
            raise ValueError('legacy research history not append-only')
        newer=advance(deepcopy(rec),data[rec['spec']['asset']])
        if newer['last_t']!=rec['last_t']:
            if newer['observed_days']!=rec['observed_days']+1 or newer['last_t']!=rec['last_t']+86400:
                raise ValueError('unexpected legacy research advance')
            hist.append(_point(newer))
        current['tracks'][k]=newer
    # No timestamp changes for an idempotent same-day replay; status transition is meaningful.
    if previous is None or current!=previous:
        current['updated_at']=now.isoformat()
    return current


def public_report(state):
    tracks=[]
    for k,r in state['tracks'].items():
        point=_point(r)
        tracks.append({'id':k,'asset':r['spec']['asset'],'logic':r['spec']['logic'],'source':r['source'],
          'started_at':r['started_at'],'initial_usd':CAPITAL,'status':r['status'],
          'excess_vs_hold_points':r.get('excess_vs_hold_points'),'history_count':len(state['history'][k]),
          'cash_net_pct':0.0,'stress_pct':None,'qualified':False,**point})
    return {'schema':1,'paper_only':True,'real_orders':False,'count':len(tracks),'source_commit':state['source_commit'],
            'source_updated_at':state['source_updated_at'],'updated_at':state.get('updated_at'),
            'tracks':tracks,'warning':'Cohorte de recherche héritée, protocole original conservé. Les frais doublés ne sont pas mesurés dans ce registre. Aucun rapprochement avec les capitaux V3 ni validation V3.'}
