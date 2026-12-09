"""Exercise real Streamlit pages and API calls using Streamlit's native test harness."""
from streamlit.testing.v1 import AppTest

at=AppTest.from_file('app/ui.py').run(timeout=60)
assert not at.exception,at.exception
at.selectbox[0].select('I need to change the shipping address for my order.').run(timeout=30)
at.button[0].click().run(timeout=60)
assert not at.exception,at.exception
assert at.success, 'No result displayed'
at.radio[0].set_value('История и проверка').run(timeout=30)
assert not at.exception,at.exception
assert at.dataframe,'History not rendered'
at.radio[0].set_value('Аналитика').run(timeout=30)
assert not at.exception,at.exception
assert len(at.metric)==4
print('PASS: submission, result, history, analytics, metrics; live API')
