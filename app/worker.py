"""Transactional outbox -> confirmed RabbitMQ delivery -> real sklearn inference -> DB -> ACK."""
import json
import os
import time
import uuid
import joblib
import pika
from prometheus_client import Counter,Histogram,Gauge,start_http_server
from app.common import connect,logger,event,model_meta

log=logger('worker')
COUNT=Counter('support_predictions_total','Committed predictions',['category','model_version'])
ERRORS=Counter('support_worker_errors_total','Worker errors')
LATENCY=Histogram('support_inference_seconds','CPU model prediction time',buckets=(.001,.005,.01,.025,.05,.1,.5,1,5))
AGE=Histogram('support_end_to_end_seconds','Accept to committed prediction',buckets=(.1,.25,.5,1,2,5,10,30,60))
CONF=Histogram('support_confidence','Maximum uncalibrated model probability',buckets=(.1,.2,.3,.4,.5,.6,.7,.8,.9,1))
LAST=Gauge('support_last_success_timestamp_seconds','Last committed prediction')
PUBLISHED=Counter('support_outbox_published_total','Confirmed published outbox events')


def broker():
    params=pika.URLParameters(os.getenv('AMQP_URL','amqp://support:support_local@rabbitmq:5672/%2F'))
    params.heartbeat=30
    params.blocked_connection_timeout=10
    conn=pika.BlockingConnection(params)
    ch=conn.channel()
    ch.queue_declare(queue='support.failed',durable=True)
    ch.queue_declare(queue='support.tickets',durable=True,arguments={
        'x-dead-letter-exchange':'','x-dead-letter-routing-key':'support.failed'})
    ch.basic_qos(prefetch_count=1)
    ch.confirm_delivery()
    return conn,ch


def dispatch(ch):
    with connect() as conn,conn.cursor() as cur:
        cur.execute('SELECT id,ticket_id FROM outbox WHERE published_at IS NULL ORDER BY id LIMIT 20 FOR UPDATE SKIP LOCKED')
        for row in cur.fetchall():
            ch.basic_publish(exchange='',routing_key='support.tickets',mandatory=True,
                body=json.dumps({'ticket_id':str(row['ticket_id'])}),
                properties=pika.BasicProperties(delivery_mode=2,content_type='application/json',message_id=str(row['id'])))
            cur.execute('UPDATE outbox SET published_at=now() WHERE id=%s',(row['id'],))
            PUBLISHED.inc()


def process(ch,method,body,pipeline,meta):
    ident=None
    try:
        ident=str(uuid.UUID(json.loads(body)['ticket_id']))
        with connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT * FROM tickets WHERE id=%s FOR UPDATE',(ident,))
            row=cur.fetchone()
            if not row: raise ValueError('Unknown ticket id')
            if row['status'] in ('processed','failed'):
                ch.basic_ack(method.delivery_tag)
                event(log,'duplicate_ignored',ticket_id=ident)
                return
            start=time.perf_counter()
            prob=pipeline.predict_proba([row['text']])[0]
            idx=int(prob.argmax())
            category=str(pipeline.classes_[idx]); confidence=float(prob[idx])
            inference=time.perf_counter()-start
            cur.execute('''UPDATE tickets SET status='processed',category=%s,confidence=%s,model_version=%s,
                inference_ms=%s,processed_at=now(),end_to_end_ms=extract(epoch from(now()-created_at))*1000,
                attempts=attempts+1,error=NULL WHERE id=%s RETURNING end_to_end_ms''',
                (category,confidence,meta['version'],inference*1000,ident))
            age=cur.fetchone()['end_to_end_ms']/1000
        COUNT.labels(category,meta['version']).inc(); LATENCY.observe(inference)
        AGE.observe(max(age,0)); CONF.observe(confidence); LAST.set_to_current_time()
        ch.basic_ack(method.delivery_tag)
        event(log,'prediction_committed',ticket_id=ident,category=category,model_version=meta['version'],inference_ms=inference*1000)
    except Exception as exc:
        ERRORS.inc()
        event(log,'prediction_error',ticket_id=ident,error=type(exc).__name__)
        # DB outage closes the broker session below; RabbitMQ redelivers unacked work.
        if ident:
            with connect() as conn,conn.cursor() as cur:
                cur.execute('''UPDATE tickets SET attempts=attempts+1,
                    status=CASE WHEN attempts>=2 THEN 'failed' ELSE 'queued' END,error=%s
                    WHERE id=%s AND status='queued' RETURNING attempts''',(type(exc).__name__,ident))
                row=cur.fetchone()
            ch.basic_nack(method.delivery_tag,requeue=bool(row and row['attempts']<3))
        else:
            ch.basic_nack(method.delivery_tag,requeue=False)


def main():
    start_http_server(8001)
    pipeline=joblib.load('models/model.joblib'); meta=model_meta()
    event(log,'model_loaded',version=meta['version'],categories=meta['categories'])
    while True:
        conn=None
        try:
            conn,ch=broker()
            while conn.is_open:
                dispatch(ch)
                method,props,body=ch.basic_get(queue='support.tickets',auto_ack=False)
                if method: process(ch,method,body,pipeline,meta)
                else: conn.sleep(.2)
        except Exception as exc:
            ERRORS.inc(); event(log,'worker_reconnecting',error=type(exc).__name__)
            time.sleep(2)
        finally:
            if conn and conn.is_open: conn.close()


if __name__=='__main__': main()
