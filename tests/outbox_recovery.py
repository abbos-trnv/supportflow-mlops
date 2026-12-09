"""Stop worker, accept ticket durably, restart worker and assert recovery through RabbitMQ."""
import json
from pathlib import Path
import subprocess
from integration import fetch,eventually,complete

ROOT=Path(__file__).resolve().parents[1]


def main():
    (ROOT/'evidence').mkdir(exist_ok=True)
    subprocess.run(['docker','compose','stop','worker'],cwd=ROOT,check=True)
    try:
        row=fetch('/tickets',dict(text='I want to get an invoice for my last purchase.',channel='web'))
        assert row['status']=='queued'
    finally:
        subprocess.run(['docker','compose','start','worker'],cwd=ROOT,check=True)
    result=eventually(lambda:complete(row['id']))
    evidence=dict(status='passed',ticket_id=result['id'],final_status=result['status'],category=result['category'],
                  model_version=result['model_version'],description='API accepted while worker was stopped; durable outbox recovered on worker restart.')
    (ROOT/'evidence/recovery.json').write_text(json.dumps(evidence,indent=2))
    print(json.dumps(evidence,indent=2))


if __name__=='__main__': main()
