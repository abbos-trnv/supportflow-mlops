"""Provisioning generator: no manual dashboard import required."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
prom={'type':'prometheus','uid':'support-prom'}
db={'type':'postgres','uid':'support-db'}
panels=[]


def panel(title,typ,query,source,unit='short',width=12,height=8):
    i=len(panels)
    target={'refId':'A','datasource':source}
    if source==prom: target.update(expr=query,legendFormat='{{category}}')
    else: target.update(rawSql=query,rawQuery=True,editorMode='code',format='table')
    panels.append(dict(id=i+1,title=title,type=typ,datasource=source,targets=[target],
        gridPos={'x':(i%2)*12,'y':(i//2)*8,'w':width,'h':height},
        fieldConfig={'defaults':{'unit':unit},'overrides':[]},options={}))


panel('Поток предсказаний — в секунду','timeseries',
      'sum(rate(support_predictions_total[1m])) or vector(0)',prom,'ops')
panel('Время ML-инференса — p95','timeseries',
      'histogram_quantile(0.95,sum by(le)(rate(support_inference_seconds_bucket[1m])))',prom,'s')
panel('От приёма до результата — p95','timeseries',
      'histogram_quantile(0.95,sum by(le)(rate(support_end_to_end_seconds_bucket[1m])))',prom,'s')
panel('Ошибки воркера / секунду','timeseries','rate(support_worker_errors_total[1m])',prom,'ops')
filters="""$__timeFilter(t.created_at) AND ('__all' IN (${channel:sqlstring}) OR t.channel IN (${channel:sqlstring}))
 AND ('__all' IN (${category:sqlstring}) OR t.category IN (${category:sqlstring}))"""
panel('Нагрузка команд — обращения по категориям','barchart',
      f"SELECT coalesce(t.category,'WAITING') AS category,count(*) AS tickets FROM tickets t WHERE {filters} GROUP BY 1 ORDER BY 2 DESC",db)
panel('Доля исправлений среди проверенных','stat',
      f"SELECT 100.0*count(*) FILTER(WHERE f.category<>t.category)/nullif(count(f.ticket_id),0) AS correction_percent FROM tickets t JOIN feedback f ON f.ticket_id=t.id WHERE {filters}",db,'percent')
panel('Низкая уверенность — на ручную проверку','stat',
      f"SELECT count(*) AS needs_review FROM tickets t WHERE t.status='processed' AND t.confidence<0.65 AND {filters}",db)
panel('Версия модели и результаты','table',
      f"SELECT coalesce(t.model_version,'WAITING') AS model_version,count(*) AS tickets,avg(t.confidence) AS avg_confidence,avg(t.end_to_end_ms) AS avg_latency_ms FROM tickets t WHERE {filters} GROUP BY 1",db)
panel('ETL-витрина: распределение нагрузки (UTC, без фильтров)','table',
      'SELECT * FROM category_daily ORDER BY day DESC,tickets DESC LIMIT 100',db)
panel('Свежесть ETL — секунд с обновления','stat',
      'SELECT extract(epoch FROM(now()-max(finished_at))) AS seconds_since_etl FROM etl_runs',db,'s')
dashboard=dict(uid='supportflow',title='SupportFlow • Операции и бизнес',schemaVersion=39,version=1,
    timezone='utc',refresh='5s',time={'from':'now-24h','to':'now'},panels=panels,
    templating={'list':[
        dict(name='channel',label='Канал',type='custom',query='web,email,chat',multi=True,includeAll=True,
             allValue="'__all'",current={'text':'All','value':'$__all'}),
        dict(name='category',label='Категория',type='query',datasource=db,
             query="SELECT DISTINCT category FROM tickets WHERE category IS NOT NULL ORDER BY 1",
             definition="SELECT DISTINCT category FROM tickets WHERE category IS NOT NULL ORDER BY 1",
             multi=True,includeAll=True,allValue="'__all'",refresh=1,current={'text':'All','value':'$__all'})]})
(ROOT/'monitoring/dashboards/supportflow.json').write_text(json.dumps(dashboard,ensure_ascii=False,indent=2),encoding='utf-8')
