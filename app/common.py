import json
import logging
import os
from pathlib import Path
import psycopg2
from psycopg2.extras import RealDictCursor


def connect():
    return psycopg2.connect(os.getenv('DATABASE_URL','postgresql://support:support_local@postgres/supportflow'),
                            connect_timeout=5, cursor_factory=RealDictCursor)


def logger(name):
    log=logging.getLogger(name)
    log.setLevel(logging.INFO)
    if not log.handlers:
        Path('/srv/logs').mkdir(parents=True,exist_ok=True)
        for handler in (logging.StreamHandler(),logging.FileHandler('/srv/logs/'+name+'.jsonl')):
            handler.setFormatter(logging.Formatter('%(message)s'))
            log.addHandler(handler)
    return log


def event(log, action, **fields):
    log.info(json.dumps(dict(event=action,**fields),ensure_ascii=False,default=str))


def init_schema():
    with connect() as conn, conn.cursor() as cur:
        cur.execute('''
        CREATE TABLE IF NOT EXISTS tickets (
          id UUID PRIMARY KEY, request_key TEXT UNIQUE NOT NULL,
          text TEXT NOT NULL, channel TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'queued', created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          processed_at TIMESTAMPTZ, category TEXT, confidence DOUBLE PRECISION,
          model_version TEXT, inference_ms DOUBLE PRECISION, end_to_end_ms DOUBLE PRECISION,
          attempts INT NOT NULL DEFAULT 0, error TEXT);
        CREATE INDEX IF NOT EXISTS tickets_created_idx ON tickets(created_at DESC);
        CREATE INDEX IF NOT EXISTS tickets_category_idx ON tickets(category,created_at DESC);
        CREATE TABLE IF NOT EXISTS outbox (
          id BIGSERIAL PRIMARY KEY,ticket_id UUID UNIQUE NOT NULL REFERENCES tickets(id),
          published_at TIMESTAMPTZ);
        CREATE TABLE IF NOT EXISTS feedback (
          ticket_id UUID PRIMARY KEY REFERENCES tickets(id), category TEXT NOT NULL,
          reviewed_at TIMESTAMPTZ NOT NULL DEFAULT now());
        CREATE TABLE IF NOT EXISTS category_daily (
          day DATE NOT NULL,category TEXT NOT NULL,channel TEXT NOT NULL,model_version TEXT NOT NULL,
          tickets BIGINT NOT NULL,reviewed BIGINT NOT NULL,corrected BIGINT NOT NULL,
          avg_confidence DOUBLE PRECISION,avg_latency_ms DOUBLE PRECISION,
          PRIMARY KEY(day,category,channel,model_version));
        CREATE TABLE IF NOT EXISTS etl_runs (
          id BIGSERIAL PRIMARY KEY,finished_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          rows_written INT NOT NULL,source_count BIGINT NOT NULL,run_id TEXT);
        DO $$ BEGIN
          IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='grafana_ro') THEN
            CREATE ROLE grafana_ro LOGIN PASSWORD 'grafana_readonly_local';
          END IF;
        END $$;
        ALTER ROLE grafana_ro SET default_transaction_read_only=on;
        GRANT USAGE ON SCHEMA public TO grafana_ro;
        GRANT SELECT ON tickets,feedback,category_daily,etl_runs TO grafana_ro;
        ''')


def model_meta():
    return json.loads(Path('models/metadata.json').read_text(encoding='utf-8'))
