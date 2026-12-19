from streamlit.testing.v1 import AppTest
from unittest.mock import patch
import pandas as pd
a=AppTest.from_file("app.py",default_timeout=90).run()
next(x for x in a.button if x.label=="Explore sample data").click().run()
assert not a.exception,a.exception
for p in a.sidebar.radio[0].options:
 a.sidebar.radio[0].set_value(p).run()
 assert not a.exception,a.exception
 print(p,len(a.get("download_button")),flush=True)
 if 'Reports' in p: assert len(a.get('download_button'))==4
 if 'Forecast' in p: assert a.metric
df=pd.read_csv('sales_data.csv').iloc[:4].copy()
df['Product']='Sample'
with patch('pandas.read_csv',return_value=df):
 for p in a.sidebar.radio[0].options:
  if 'Reports' in p or 'Forecast' in p:
   a.sidebar.radio[0].set_value(p).run()
   assert not a.exception and a.warning
   print(p,'short history passed')
a=AppTest.from_file("app.py",default_timeout=30).run()
next(x for x in a.button if x.label=="Explore sample data").click().run()
next(x for x in a.button if x.label=="Review inventory").click().run()
assert a.sidebar.radio[0].value=='Inventory health'
a.number_input[0].set_value(2).run()
a.number_input[1].set_value(1).run()
a.sidebar.radio[0].set_value('Overview').run()
assert a.session_state.rules==(2,1,14)
assert a.metric[3].value!='8 / 15'
print('Reorder change persisted',a.metric[3].value)
a.sidebar.radio[0].set_value('Forecast').run()
for days in [30,90]:
    a.main.selectbox[1].set_value(days).run()
    assert not a.exception and len(a.dataframe[0].value)==days
print('Forecast horizons passed')
