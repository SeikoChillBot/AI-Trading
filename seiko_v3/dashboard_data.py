"""Read-only presentation data. No changes to frozen policies or observations."""
from __future__ import annotations
import json
from pathlib import Path
from seiko_v3.engine import MarketData, compare, ENGINE_POLICY_VERSION


def historical_replays(bars, robots):
    market = MarketData(bars)
    results = {}
    for r in robots:
        if r['status']=='archived' or r.get('engine_policy_version') != ENGINE_POLICY_VERSION:
            continue
        history = r.get('historical',{}).get('holdout') or {}
        model = history.get('strategy') or {}
        start,end=model.get('start'),model.get('end')
        if start is None or end is None:
            continue
        evaluated = compare(r['spec'],market,start,end,fee=model['fee'],initial=model['initial_equity'])
        if any(abs(evaluated[k]['net_pct']-history[k]['net_pct'])>1e-6 for k in ('strategy','hold','cash','stress')):
            # Never display a re-computed curve that disagrees with the frozen report.
            continue
        series={k:{d:100*(v/evaluated[k]['initial_equity']-1) for d,v in evaluated[k]['curve']} for k in ('strategy','hold','cash','stress')}
        names={'strategy':'net_pct','hold':'hold_pct','cash':'cash_pct','stress':'stress_pct'}
        results[r['id']]={'start':start,'end':end,'scope':'historical_holdout_not_proof',
                          'points':[{'as_of':d,**{names[k]:round(series[k][d],6) for k in names}} for d in series['strategy']]}
    return {'schema':1,'paper_only':True,'real_orders':False,'replays':results}


def legacy_snapshot(root, archive):
    def read(path):return json.loads((root/path).read_text(encoding='utf-8'))
    a=read('reports/realistic_metrics.json');b=read('reports/multi_asset_micro_metrics.json')
    group_a={'name':'Crypto V2','start':a['initial_total_usd'],'capital':a['latest_total_usd'],'net_pct':a['total_return_pct'],'date':a['updated_at'],'evaluated':a['evaluated_strategies'],'strategies':[]}
    group_b={'name':'Multi-actifs V2','start':b['starting_usd'],'capital':b['capital_usd'],'net_pct':b['return_pct'],'date':b['updated_at'],'evaluated':b['evaluated_count'],'strategies':[]}
    for group,orig in ((group_a,a),(group_b,b)):
        for row in orig['strategies']:
            group['strategies'].append({'name':row['strategy'],'asset':row['asset'],'capital':row['capital_usd'],
              'net_pct':row['return_pct'],'drawdown_pct':row['max_observed_drawdown_pct'],
              'fees':row.get('fees_paid_usd',row.get('fees_usd')),'trades':row.get('completed_roundtrips',row.get('closed_roundtrips')),
              'hold':row['strategy'].endswith('_hold')})
    return {'schema':1,'paper_only':True,'real_orders':False,'source_commit':archive['source_commit'],'groups':[group_a,group_b],'source_paths':['reports/realistic_metrics.json','reports/multi_asset_micro_metrics.json'],'warning':'Instantané des générations archivées. Ces résultats ne sont pas ceux des nouveaux robots V3.'}
