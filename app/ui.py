import os
import time
import uuid
import pandas as pd
import requests
import streamlit as st

API=os.getenv('API_URL','http://api:8000')


def call(path,method='get',**kwargs):
    try:
        response=requests.request(method,API+path,timeout=15,**kwargs)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        st.error('Сервис временно недоступен или запрос отклонён. '+str(exc))
        st.stop()


st.set_page_config(page_title='SupportFlow',page_icon='📬',layout='wide')
st.markdown('''<style>
.stApp {background:linear-gradient(135deg,#f4f7fc,#eef3f8);color:#152540}
h1,h2,h3 {letter-spacing:-.035em}
div[data-testid="stMetric"] {background:white;border:1px solid #dbe5ef;border-radius:16px;padding:18px}
div[data-testid="stVerticalBlockBorderWrapper"] {border-radius:16px}
.hero {background:#14253f;color:white;padding:25px 30px;border-radius:22px;margin-bottom:24px}
.hero h1 {color:white;margin:0}.hero p {color:#cad9ec;font-size:17px;margin-bottom:0}
</style>''',unsafe_allow_html=True)
st.markdown('<div class="hero"><h1>SupportFlow</h1><p>От обращения клиента — к правильной команде поддержки</p></div>',unsafe_allow_html=True)
with st.sidebar:
    st.markdown('### Центр поддержки')
    page=st.radio('Раздел',['Новое обращение','История и проверка','Аналитика'],label_visibility='collapsed')
    st.divider()
    st.caption('ML-модель понимает английские обращения. Интерфейс — на русском.')
    st.link_button('Swagger / OpenAPI','http://localhost:18000/docs')
    st.link_button('Grafana','http://localhost:13000')
    st.caption('Локальный учебный сервис • CPU inference')
meta=call('/model')
if page=='Новое обращение':
    left,right=st.columns([1.65,1])
    with left:
        st.subheader('Куда направить обращение?')
        st.caption('Введите текст на английском. Результат появится после обработки через RabbitMQ.')
        examples=['I was charged twice for the same order. Please help me get a refund.',
                  'I need to change the shipping address for my order.',
                  'I cannot access my account. How can I recover my password?']
        selected=st.selectbox('Пример',['Свой текст']+examples)
        with st.form('ticket'):
            text=st.text_area('Текст обращения',value='' if selected=='Свой текст' else selected,height=160,max_chars=3000)
            channel=st.selectbox('Канал',['web','email','chat'])
            sent=st.form_submit_button('Определить категорию',type='primary',use_container_width=True)
        if sent:
            if len(text.strip())<8: st.warning('Введите минимум 8 символов.')
            else:
                row=call('/tickets','post',json=dict(text=text,channel=channel,request_key=str(uuid.uuid4())))
                st.session_state['ticket_id']=row['id']
        if st.session_state.get('ticket_id'):
            ident=st.session_state['ticket_id']
            with st.spinner('Обращение обрабатывается…'):
                row=call('/tickets/'+ident)
                for _ in range(20):
                    if row['status']!='queued': break
                    time.sleep(.3); row=call('/tickets/'+ident)
            if row['status']=='processed':
                st.success('Направление: '+row['category'])
                a,b=st.columns(2)
                a.metric('Уверенность модели',f"{row['confidence']:.0%}")
                b.metric('От приёма до результата',f"{row['end_to_end_ms']:.0f} мс")
                st.caption('Уверенность — оценка модели, а не гарантия правильного ответа.')
                st.code(row['id'],language=None)
            elif row['status']=='failed': st.error('Обработка завершилась ошибкой. Проверьте журнал воркера.')
            else:
                st.info('Запрос в очереди. Его можно найти в истории.')
                if st.button('Проверить результат'): st.rerun()
    with right:
        with st.container(border=True):
            st.markdown('### Как это работает')
            st.write('1. Сохраняем обращение в PostgreSQL.\n\n2. Передаём событие через RabbitMQ.\n\n3. Модель выбирает категорию.\n\n4. Сохраняем результат и метрики.')
        with st.container(border=True):
            st.markdown('### Запустить демонстрацию')
            st.caption('12 английских примеров из отложенной выборки. Разметка не передаётся модели.')
            if st.button('Отправить 12 обращений',use_container_width=True):
                batch=call('/demo','post',params={'count':12})
                st.success(f"Отправлено: {batch['count']}. Откройте историю или аналитику.")
            st.caption('Версия: '+meta['version'])
elif page=='История и проверка':
    st.subheader('История обращений')
    a,b,c=st.columns(3)
    category=a.selectbox('Категория',['Все']+meta['categories'])
    channel=b.selectbox('Канал',['Все','web','email','chat'])
    status=c.selectbox('Статус',['Все','queued','processed','failed'])
    params={'limit':200}
    for k,v in [('category',category),('channel',channel),('status',status)]:
        if v!='Все': params[k]=v
    if st.button('Обновить историю'): st.rerun()
    rows=call('/tickets',params=params)
    if rows:
        frame=pd.DataFrame(rows)
        st.dataframe(frame[['id','created_at','text','channel','status','category','confidence','reviewed_category']],use_container_width=True,hide_index=True)
        processed=[r for r in rows if r['status']=='processed']
        if processed:
            st.markdown('### Проверить ответ модели')
            choices={r['id']:r for r in processed}
            ident=st.selectbox('Обращение',list(choices),format_func=lambda x:choices[x]['text'][:95])
            st.write('Предсказание: **'+choices[ident]['category']+'**')
            with st.form('review'):
                truth=st.selectbox('Правильная категория',meta['categories'],index=meta['categories'].index(choices[ident]['category']))
                if st.form_submit_button('Сохранить проверку'):
                    call('/tickets/'+ident+'/feedback','post',json={'category':truth})
                    st.success('Проверка сохранена. Показатель исправлений обновится в аналитике.')
    else: st.info('Обращений по этим фильтрам пока нет.')
else:
    st.subheader('Аналитика поддержки')
    a,b,c=st.columns(3)
    hours=a.selectbox('Период, часов',[1,24,168],index=1)
    channel=b.selectbox('Канал',['Все','web','email','chat'])
    category=c.selectbox('Категория',['Все']+meta['categories'])
    params={'hours':hours}
    if channel!='Все': params['channel']=channel
    if category!='Все': params['category']=category
    if st.button('Обновить аналитику'): st.rerun()
    data=call('/analytics',params=params); s=data['summary']
    cols=st.columns(4)
    cols[0].metric('Всего обращений',s['total']); cols[1].metric('Обработано',s['processed'])
    cols[2].metric('В очереди',s['queued'])
    cols[3].metric('Исправлено среди проверенных',f"{s['corrected']/s['reviewed']:.0%}" if s['reviewed'] else 'Нет проверок')
    left,right=st.columns(2)
    with left:
        st.markdown('#### Нагрузка по категориям')
        if data['categories']: st.bar_chart(pd.DataFrame(data['categories']).set_index('category'))
        else: st.info('Появится после первого обращения.')
    with right:
        st.markdown('#### Поступление обращений')
        if data['timeline']:
            timeline=pd.DataFrame(data['timeline']); timeline['time']=pd.to_datetime(timeline['time'])
            st.line_chart(timeline.set_index('time'))
        else: st.info('Пока нет данных.')
    st.caption(f"Проверено вручную: {s['reviewed']}. Выборка проверок может быть смещена; это не общая accuracy.")
    with st.expander('Витрина Dagster — все категории и каналы (UTC)'):
        st.caption('Эта секция показывает полную витрину, фильтры выше к ней не применяются. Обновление каждую минуту.')
        if data['daily']: st.dataframe(pd.DataFrame(data['daily']),hide_index=True,use_container_width=True)
        if data['etl_runs']: st.dataframe(pd.DataFrame(data['etl_runs']),hide_index=True,use_container_width=True)
    with st.expander('Качество на отложенной выборке'):
        st.json({k:meta[k] for k in ('accuracy','macro_f1','train_rows','test_rows','evaluation','limitations')})
