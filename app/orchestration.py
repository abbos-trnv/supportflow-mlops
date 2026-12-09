from dagster import Definitions,DefaultScheduleStatus,ScheduleDefinition,job,op
from app.common import connect,logger,event

log=logger('etl')


def refresh(run_id='manual'):
    with connect() as conn,conn.cursor() as cur:
        # Rebuild small demo mart atomically; source and feedback counts share one snapshot.
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        cur.execute('SELECT pg_advisory_xact_lock(918247)')
        cur.execute('DELETE FROM category_daily')
        cur.execute('''INSERT INTO category_daily(day,category,channel,model_version,tickets,reviewed,corrected,avg_confidence,avg_latency_ms)
            SELECT (t.created_at AT TIME ZONE 'UTC')::date,t.category,t.channel,t.model_version,count(*),
              count(f.ticket_id),count(*) FILTER(WHERE f.category<>t.category),avg(t.confidence),avg(t.end_to_end_ms)
            FROM tickets t LEFT JOIN feedback f ON f.ticket_id=t.id WHERE t.status='processed'
            GROUP BY 1,2,3,4''')
        written=cur.rowcount
        cur.execute("SELECT count(*) AS n FROM tickets WHERE status='processed'")
        source=cur.fetchone()['n']
        cur.execute('INSERT INTO etl_runs(rows_written,source_count,run_id) VALUES(%s,%s,%s)',(written,source,run_id))
    event(log,'mart_refreshed',rows_written=written,source_count=source,run_id=run_id)
    return dict(rows_written=written,source_count=source)


@op
def daily_category_mart(context):
    result=refresh(context.run_id)
    context.log.info(str(result))


@job
def aggregate_support(): daily_category_mart()


schedule=ScheduleDefinition(job=aggregate_support,cron_schedule='* * * * *',execution_timezone='UTC',
    default_status=DefaultScheduleStatus.RUNNING)
defs=Definitions(jobs=[aggregate_support],schedules=[schedule])
