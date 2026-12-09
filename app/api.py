from contextlib import asynccontextmanager
import json
import re
import uuid
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from prometheus_client import make_asgi_app
from app.common import connect,init_schema,logger,event,model_meta

log=logger('api')


@asynccontextmanager
async def lifespan(_):
    init_schema()
    yield


api=FastAPI(title='SupportFlow API',version='1.0.0',lifespan=lifespan,
    description='English customer support routing. POST returns 202; poll GET for real asynchronous prediction.')
api.mount('/metrics',make_asgi_app())


class TicketIn(BaseModel):
    text:str=Field(min_length=8,max_length=3000)
    channel:str=Field(default='web',pattern='^(web|email|chat)$')
    request_key:str=Field(default_factory=lambda:str(uuid.uuid4()),max_length=100,min_length=1)

    @field_validator('text')
    @classmethod
    def english_input(cls,value):
        value=value.strip()
        if len(value)<8 or re.search('[\u0400-\u04ff]',value) or not re.search('[a-zA-Z]{3}',value):
            raise ValueError('This demo model supports English text only; enter at least 8 characters.')
        return value


class FeedbackIn(BaseModel):
    category:str


@api.get('/health',tags=['System'])
def health():
    with connect() as conn,conn.cursor() as cur: cur.execute('SELECT 1')
    return dict(status='ok')


@api.get('/model',tags=['System'])
def model(): return model_meta()


@api.post('/tickets',status_code=202,tags=['Tickets'])
def create_ticket(body:TicketIn):
    ident=str(uuid.uuid4())
    with connect() as conn,conn.cursor() as cur:
        cur.execute('''INSERT INTO tickets(id,request_key,text,channel) VALUES(%s,%s,%s,%s)
            ON CONFLICT(request_key) DO NOTHING RETURNING id''',(ident,body.request_key,body.text,body.channel))
        row=cur.fetchone()
        if not row:
            cur.execute('SELECT * FROM tickets WHERE request_key=%s',(body.request_key,))
            prior=cur.fetchone()
            if prior['text']!=body.text or prior['channel']!=body.channel:
                raise HTTPException(409,'request_key already used for another payload')
            return prior
        cur.execute('INSERT INTO outbox(ticket_id) VALUES(%s)',(ident,))
        cur.execute('SELECT * FROM tickets WHERE id=%s',(ident,))
        result=cur.fetchone()
    event(log,'ticket_accepted',ticket_id=ident,channel=body.channel)
    return result


@api.get('/tickets',tags=['Tickets'])
def tickets(limit:int=Query(100,ge=1,le=500),category:str|None=None,channel:str|None=None,
            status:str|None=None,hours:int=Query(24,ge=1,le=720)):
    with connect() as conn,conn.cursor() as cur:
        cur.execute('''SELECT t.*,f.category AS reviewed_category FROM tickets t LEFT JOIN feedback f ON f.ticket_id=t.id
          WHERE t.created_at>=now()-(%s*interval '1 hour') AND (%s IS NULL OR t.category=%s)
          AND (%s IS NULL OR t.channel=%s) AND (%s IS NULL OR t.status=%s)
          ORDER BY t.created_at DESC LIMIT %s''',(hours,category,category,channel,channel,status,status,limit))
        return cur.fetchall()


@api.get('/tickets/{ticket_id}',tags=['Tickets'])
def ticket(ticket_id:uuid.UUID):
    with connect() as conn,conn.cursor() as cur:
        cur.execute('SELECT * FROM tickets WHERE id=%s',(str(ticket_id),))
        row=cur.fetchone()
        if not row: raise HTTPException(404,'Ticket not found')
        return row


@api.post('/tickets/{ticket_id}/feedback',tags=['Feedback'])
def feedback(ticket_id:uuid.UUID,body:FeedbackIn):
    if body.category not in model_meta()['categories']: raise HTTPException(422,'Unknown category')
    with connect() as conn,conn.cursor() as cur:
        cur.execute('SELECT status FROM tickets WHERE id=%s',(str(ticket_id),))
        row=cur.fetchone()
        if not row: raise HTTPException(404,'Ticket not found')
        if row['status']!='processed': raise HTTPException(409,'Wait for prediction')
        cur.execute('''INSERT INTO feedback(ticket_id,category) VALUES(%s,%s)
            ON CONFLICT(ticket_id) DO UPDATE SET category=excluded.category,reviewed_at=now()''',(str(ticket_id),body.category))
    event(log,'feedback_saved',ticket_id=str(ticket_id),category=body.category)
    return dict(status='saved')


@api.get('/analytics',tags=['Analytics'])
def analytics(hours:int=Query(24,ge=1,le=720),channel:str|None=None,category:str|None=None):
    filters='''t.created_at>=now()-(%s*interval '1 hour') AND (%s IS NULL OR t.channel=%s)
               AND (%s IS NULL OR t.category=%s)'''
    params=(hours,channel,channel,category,category)
    with connect() as conn,conn.cursor() as cur:
        cur.execute(f'''SELECT count(*) AS total,count(*) FILTER(WHERE status='processed') AS processed,
            count(*) FILTER(WHERE status='queued') AS queued,count(*) FILTER(WHERE status='failed') AS failed,
            avg(confidence) AS avg_confidence,avg(end_to_end_ms) AS avg_latency_ms,
            count(f.ticket_id) AS reviewed,count(*) FILTER(WHERE f.category<>t.category) AS corrected
            FROM tickets t LEFT JOIN feedback f ON f.ticket_id=t.id WHERE {filters}''',params)
        summary=cur.fetchone()
        cur.execute(f'''SELECT coalesce(t.category,'WAITING') AS category,count(*) AS tickets FROM tickets t
            WHERE {filters} GROUP BY 1 ORDER BY 2 DESC''',params)
        categories=cur.fetchall()
        cur.execute(f'''SELECT date_trunc('minute',t.created_at) AS time,count(*) AS tickets FROM tickets t
            WHERE {filters} GROUP BY 1 ORDER BY 1''',params)
        timeline=cur.fetchall()
        cur.execute('SELECT * FROM etl_runs ORDER BY finished_at DESC LIMIT 5')
        runs=cur.fetchall()
        cur.execute('SELECT * FROM category_daily ORDER BY day DESC,tickets DESC LIMIT 100')
        daily=cur.fetchall()
    return dict(summary=summary,categories=categories,timeline=timeline,etl_runs=runs,daily=daily)


@api.post('/demo',status_code=202,tags=['Demo'])
def demo(count:int=Query(12,ge=1,le=100)):
    samples=json.loads(Path('data/demo.json').read_text())
    ids=[]
    for i in range(count):
        sample=samples[i%len(samples)]
        row=create_ticket(TicketIn(text=sample['text'],channel=['web','email','chat'][i%3]))
        ids.append(row['id'])
    return dict(ids=ids,count=len(ids))
