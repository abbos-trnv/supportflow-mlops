"""Run against the real Compose stack. Standard library; no mocked model or broker."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT=Path(__file__).resolve().parents[1]
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
API='http://127.0.0.1:18000'
GRAFANA='http://127.0.0.1:13000'
PROM='http://127.0.0.1:19090'


def fetch(path,body=None,method=None,base=API,auth=False):
    headers={}
    if body is not None: headers['Content-Type']='application/json'
    if auth: headers['Authorization']='Basic '+base64.b64encode(b'admin:supportflow_local').decode()
    request=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,
                                   headers=headers,method=method)
    with HTTP.open(request,timeout=20) as response: return json.load(response)


def eventually(check,timeout=240):
    deadline=time.monotonic()+timeout
    last=None
    while time.monotonic()<deadline:
        try: return check()
        except Exception as exc: last=exc; time.sleep(2)
    raise AssertionError(f'Timed out: {last}')


def complete(ident):
    row=fetch('/tickets/'+ident)
    assert row['status']=='processed',row
    assert row['model_version']=='bitext-tfidf-lr-v1' and 0<=row['confidence']<=1,row
    return row


def prom(expr):
    return fetch('/api/v1/query?'+urllib.parse.urlencode({'query':expr}),base=PROM)['data']['result']


def main():
    (ROOT/'evidence').mkdir(exist_ok=True)
    eventually(lambda: fetch('/health'))
    meta=fetch('/model'); assert len(meta['categories'])==11
    schema=fetch('/openapi.json'); assert '/tickets/{ticket_id}/feedback' in schema['paths']
    payload=dict(text='I need to change my shipping address before the order arrives.',channel='email',request_key='smoke-'+str(uuid.uuid4()))
    first=fetch('/tickets',payload); second=fetch('/tickets',payload)
    assert first['id']==second['id'],'Idempotency broken'
    try:
        fetch('/tickets',{**payload,'text':'I want to recover my password.'})
        raise AssertionError('Mismatched payload must fail')
    except urllib.error.HTTPError as exc: assert exc.code==409
    row=eventually(lambda:complete(first['id']))
    # Demonstration correction is deliberately different; not a claim of ground truth.
    corrected=next(c for c in meta['categories'] if c!=row['category'])
    fetch('/tickets/'+first['id']+'/feedback',dict(category=corrected))
    try:
        fetch('/tickets',dict(text='Хочу вернуть деньги за заказ'))
        raise AssertionError('Unsupported language must fail')
    except urllib.error.HTTPError as exc: assert exc.code==422
    examples=json.loads((ROOT/'data/demo.json').read_text())[:22]
    start=time.perf_counter()
    def submit(i):
        begin=time.perf_counter()
        result=fetch('/tickets',dict(text=examples[i]['text'],channel=['web','email','chat'][i%3]))
        return result['id'],time.perf_counter()-begin
    with ThreadPoolExecutor(max_workers=3) as pool:
        submitted=list(pool.map(submit,range(len(examples))))
    def all_done(): return [complete(ident) for ident,_ in submitted]
    rows=eventually(all_done)
    elapsed=time.perf_counter()-start
    filtered=fetch('/tickets?channel=email&category='+urllib.parse.quote(row['category']))
    assert filtered and all(t['channel']=='email' and t['category']==row['category'] for t in filtered)
    analytic=fetch('/analytics')
    assert analytic['summary']['reviewed']>=1 and analytic['summary']['corrected']>=1
    # Require a naturally scheduled Dagster run after our fresh predictions; no manual SQL refresh.
    expected=analytic['summary']['processed']
    def etl_ready():
        data=fetch('/analytics')
        assert data['etl_runs'] and data['etl_runs'][0]['source_count']>=expected,data['etl_runs']
        assert data['daily']
        return data['etl_runs'][0]
    etl=eventually(etl_ready,300)
    # ETL waiting can exceed the one-minute rate window. Generate fresh real events
    # so the latency panels are checked under load rather than when legitimately idle.
    fresh=fetch('/demo?count=12',{},method='POST')
    eventually(lambda:[complete(ident) for ident in fresh['ids']])
    def prom_ready():
        targets=fetch('/api/v1/targets',base=PROM)['data']['activeTargets']
        assert targets and all(t['health']=='up' for t in targets),targets
        assert prom('sum(support_predictions_total)')
        return targets
    eventually(prom_ready)
    dashboard=json.loads((ROOT/'monitoring/dashboards/supportflow.json').read_text())
    # Grafana skips formatter escaping for a custom All value (even :sqlstring).
    # Use the actual configured literal so a broken All configuration fails SQL here.
    all_values={v['name']:v['allValue'] for v in dashboard['templating']['list']}
    live=fetch('/api/dashboards/uid/supportflow',base=GRAFANA,auth=True)
    assert len(live['dashboard']['panels'])==10
    checked=[]
    for panel in dashboard['panels']:
        target=dict(panel['targets'][0])
        if 'expr' in target:
            eventually(lambda: assert_series(target['expr']))
        else:
            target['rawSql']=target['rawSql'].replace('${channel:sqlstring}',all_values['channel']).replace('${category:sqlstring}',all_values['category'])
            end=int(time.time()*1000)
            result=fetch('/api/ds/query',dict(queries=[target],**{'from':str(end-86400000),'to':str(end)}),base=GRAFANA,auth=True)
            response=result['results']['A']
            assert not response.get('error'),response
            assert any(f.get('data',{}).get('values') and len(f['data']['values'][0]) for f in response.get('frames',[])),response
        checked.append(panel['title'])
    for endpoint in ('http://127.0.0.1:18501/_stcore/health',):
        with HTTP.open(endpoint,timeout=20) as response: assert response.status==200
    evidence=dict(status='passed',checked_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        checks=['real_async_inference','idempotent_submission','409_on_key_reuse','422_non_English',
                'feedback','history_filters','analytics','naturally_scheduled_etl','prometheus','grafana_panels','streamlit_health','openapi'],
        smoke_ticket=first['id'],category=row['category'],etl_run=etl,panels=checked,
        demonstration_feedback='One deliberately wrong review for testing the correction-rate plumbing; not real user labels.',
        throughput_probe=dict(requests=len(rows),client_concurrency=3,wall_seconds=elapsed,
             completed_per_second=len(rows)/elapsed,mean_accept_ms=statistics.mean(t for _,t in submitted)*1000,
             median_inference_ms=statistics.median(r['inference_ms'] for r in rows),
             median_end_to_end_ms=statistics.median(r['end_to_end_ms'] for r in rows),
             note='Small end-to-end demonstration, includes HTTP and polling; not a capacity benchmark.'))
    (ROOT/'evidence/integration.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(evidence,ensure_ascii=False,indent=2))


def assert_series(expr):
    result=prom(expr)
    assert result,expr
    assert any(r.get('value',[None,'NaN'])[1] not in ('NaN','+Inf','-Inf') for r in result),result
    return result


if __name__=='__main__': main()
