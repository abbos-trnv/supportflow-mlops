"""Editable A4 one-page project summary. pip install -r requirements-docs.txt."""
import json
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'deliverables/SupportFlow_onepager.pdf'


def build():
    candidates=[(Path('C:/Windows/Fonts/arial.ttf'),Path('C:/Windows/Fonts/arialbd.ttf')),
                (Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'))]
    regular,bold=next(pair for pair in candidates if all(p.exists() for p in pair))
    pdfmetrics.registerFont(TTFont('Body',str(regular)))
    pdfmetrics.registerFont(TTFont('Bold',str(bold)))
    meta=json.loads((ROOT/'models/metadata.json').read_text())
    evidence=ROOT/'evidence/integration.json'
    probe=json.loads(evidence.read_text(encoding='utf-8'))['throughput_probe'] if evidence.exists() else None
    OUT.parent.mkdir(exist_ok=True)
    c=canvas.Canvas(str(OUT),pagesize=A4)
    c.setTitle('SupportFlow — финальный MLOps-проект')
    c.setAuthor('abbos-trnv')
    w,h=A4
    navy=colors.HexColor('#14253F'); muted=colors.HexColor('#51637B'); blue=colors.HexColor('#2563EB')
    c.setFillColor(colors.HexColor('#F4F7FC')); c.rect(0,0,w,h,fill=1,stroke=0)
    c.setFillColor(navy); c.roundRect(32,h-158,w-64,126,18,fill=1,stroke=0)
    def para(text,x,y,width,size=10.5,color=navy,font='Body',leading=None):
        p=Paragraph(text,ParagraphStyle('p',fontName=font,fontSize=size,leading=leading or size*1.4,textColor=color))
        _,height=p.wrap(width,h)
        p.drawOn(c,x,y-height)
        return y-height
    para('SUPPORTFLOW',50,h-50,w-100,27,colors.white,'Bold')
    para('От обращения клиента — к правильной<br/>команде поддержки',50,h-91,w-100,15,colors.HexColor('#D5E4FA'))
    y=h-180
    def section(title,text):
        nonlocal y
        y=para(title,38,y,w-76,11,blue,'Bold')-7
        y=para(text,38,y,w-76,10.3)-17
    section('ЗАДАЧА И ЦЕННОСТЬ',
        'Интернет-магазину нужно быстро распределять обращения между направлениями поддержки. '
        'Сервис предлагает категорию, сохраняет историю и позволяет специалисту исправить ответ. '
        'Руководитель видит нагрузку команд и обращения, требующие ручной проверки.')
    section('ПОЛЬЗОВАТЕЛЬСКИЙ СЦЕНАРИЙ',
        'Английский текст → API → надёжная очередь RabbitMQ → CPU-модель → PostgreSQL → результат в UI. '
        'В интерфейсе: отправка обращения, история, фильтры, графики и проверка категории. '
        'Доступна интерактивная спецификация Swagger.')
    section('ДАННЫЕ И ML',
        f'Bitext Customer Support, CDLA-Sharing-1.0: 26 872 гибридно-синтетических примера, 11 категорий. '
        f'После удаления точных дублей: 19 419 train / 4 855 test. TF-IDF + Logistic Regression: '
        f'accuracy {meta["accuracy"]:.2%}, macro-F1 {meta["macro_f1"]:.4f} на holdout. '
        'Это не оценка качества на реальных клиентах; модель поддерживает только английский язык.')
    section('ВОСПРОИЗВОДИМАЯ MLOPS-СИСТЕМА',
        'FastAPI · Streamlit · scikit-learn · PostgreSQL · RabbitMQ · Dagster · Prometheus · Grafana. '
        'Минутный ETL формирует витрину по категории, каналу и версии модели. '
        'Transactional outbox, подтверждения брокера и идемпотентная запись сохраняют обращения при сбоях. '
        'JSON-логи важных событий хранятся в постоянном томе.')
    section('МОНИТОРИНГ И ПРОВЕРКА',
        '10 панелей Grafana: поток, задержки, ошибки, нагрузка категорий, низкая уверенность, '
        'доля исправлений среди проверенных ответов и свежесть ETL. '
        'Эта доля не называется общей accuracy. Интеграционные тесты используют настоящие '
        'модель, брокер и БД; отдельно проверяется восстановление после остановки воркера.')
    if probe:
        section('ЗАМЕР НА ЛОКАЛЬНОМ СТЕНДЕ',
            f'{probe["requests"]} обращений, 3 параллельных клиента: '
            f'{probe["completed_per_second"]:.2f} обработанных обращений/с; '
            f'медиана inference {probe["median_inference_ms"]:.2f} мс. '
            'Небольшой end-to-end тест с HTTP/polling, не предел производительности.')
    section('ЗАПУСК', 'git clone репозитория → <b>docker compose up --build -d</b><br/>'
        'UI: localhost:18501 · Swagger: localhost:18000/docs · Grafana: localhost:13000')
    assert y>45, f'One-pager overflow: {y}'
    c.setFillColor(muted); c.setFont('Body',8)
    c.drawString(38,27,'github.com/abbos-trnv/supportflow-mlops  |  Финальный проект MLOps, 2026')
    c.linkURL('https://github.com/abbos-trnv/supportflow-mlops',(38,22,w-38,38),relative=0)
    c.showPage(); c.save()
    print(OUT)


if __name__=='__main__': build()
