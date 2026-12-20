from pathlib import Path
import csv
from html import escape
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from planning import read_sales, plan, predict, validated_csv
from pdf_report import generate_pdf_report

st.set_page_config(page_title="Stockarc · Hadi Labs",page_icon=":material/stacked_line_chart:",layout="wide")
st.html("""<style>
.stMainBlockContainer{padding:3.5rem 3.5% 3rem;max-width:1540px}
[data-testid=stSidebar] [data-testid=stSidebarUserContent]{padding-top:2.2rem}
[data-testid=stSidebar] [role=radiogroup] label{padding:9px 12px;border-radius:9px;width:100%}
[data-testid=stSidebar] [role=radiogroup] label:has(input:checked){background:#24505a;color:#87f4d4}
[data-testid=stSidebar] [role=radiogroup] label p{font-weight:550}
[data-testid=stVerticalBlockBorderWrapper], [data-testid=stMetric]{border-radius:14px}
[data-testid=stMetric], [data-testid=stVerticalBlock]:has(>div>div>div>.paneltitle){background:white}
[data-testid=stMetric]{padding:15px 18px;border:1px solid #dfe7eb}
[data-testid=stMetricValue]{font-size:clamp(20px,2.2vw,34px);font-weight:650;letter-spacing:-1px}
h1{letter-spacing:-1.3px;font-size:2.15rem!important;padding:0!important}
.brand{font-size:28px;letter-spacing:-1px;font-weight:700;display:flex;align-items:center;gap:11px}
.kicker{font-size:11px;letter-spacing:1.6px;font-weight:700;color:#127568;text-transform:uppercase}
.paneltitle{font-weight:650;font-size:18px;letter-spacing:-.35px}
.sub{font-size:13px;color:#546c77;font-weight:400;letter-spacing:0}
.rowline{display:flex;justify-content:space-between;align-items:center;padding:13px 0;border-bottom:1px solid #e3eaed;font-size:14px;gap:6px}
.tag{background:#ffeddf;color:#98450b;padding:4px 8px;border-radius:6px;font-size:12px;white-space:nowrap}
[data-testid=stLayoutWrapper]:has(>div>.st-key-trend),.st-key-trend,.st-key-alerts,.st-key-plan,.st-key-chart{background:white;border-radius:14px}
.mini{display:none}
@media(max-width:900px){
.mini{display:flex;align-items:center;gap:10px;color:#123942;font-weight:750;font-size:19px}
.mini small{font-size:10px;letter-spacing:1.4px;color:#52727e}
[data-testid=stHorizontalBlock]:has([data-testid=stMetric]){display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
[data-testid=stHorizontalBlock]:has([data-testid=stMetric])>[data-testid=stColumn]{width:100%!important;min-width:0!important}
[data-testid=stMetric]{padding:10px 12px}
[data-testid=stMetricLabel] p{font-size:12px}
}
@media(max-width:770px){.stMainBlockContainer{padding-top:4rem}h1{font-size:1.7rem!important}}
</style>""")

def panel(title,detail):
    st.html(f'<div class="paneltitle">{escape(title)}<div class="sub">{escape(detail)}</div></div>')

def metrics(items):
    for col,(name,value) in zip(st.columns(len(items)),items):
        col.metric(name,value)

def plot(fig,height=285):
    fig.update_layout(height=height,margin=dict(l=0,r=12,t=12,b=0),hovermode='x unified',
        font=dict(color='#526874',size=12),plot_bgcolor='white',paper_bgcolor='white',
        legend=dict(orientation='h',y=1.17),hoverlabel=dict(bgcolor='white'))
    fig.update_yaxes(gridcolor='#e9eff1',zeroline=False,tickformat=',.0f')
    fig.update_xaxes(showgrid=False)
    st.plotly_chart(fig,config={'displayModeBar':False},theme=None,width='stretch')

def csv_button(label,frame,filename):
    export=frame.copy()
    for c in export.select_dtypes(include=['object','str','string']):
        export[c]=export[c].map(lambda x: "'"+x if isinstance(x,str) and x.lstrip().startswith(('=','+','-','@')) else x)
    st.download_button(label,export.to_csv(index=False),filename,'text/csv',icon=':material/download:')

from access import gate,logout
import io
owner,record,store=gate()
pages=['Overview','Analytics','Forecast','Inventory health','Reports']
def nav(p):
    st.session_state.page=p

with st.sidebar:
    st.html("""<div class="brand"><svg width="37" height="37" viewBox="0 0 40 40"><rect width="40" height="40" rx="11" fill="#67e5bc"/><path d="M8 28V18L16 12V28M23 28V14L31 8V28" fill="#123942"/></svg>Stockarc</div><div style="margin:1px 0 18px 48px;font-size:10px;letter-spacing:2px;color:#a5c8ca">BY HADI LABS</div>""")
    st.text(record['business'] if owner else 'Sample workspace')
    st.button('Sign out' if owner else 'Back to sign in',on_click=logout,width='stretch')
    page=st.radio("Workspace",pages,key="page")
    st.divider()
    with st.expander("Sales data",icon=":material/database:"):
        st.caption("Date, Product, Category, Units_Sold, Price, Stock_Level. Use daily records, including zero sales. Price in USD.")
        st.download_button("Sample CSV",Path('sales_data.csv').read_bytes(),'sales_data.csv','text/csv')
        if owner:
            if record['sales'] is not None:
                if st.checkbox('Confirm removal of saved sales'):
                    if st.button('Remove saved sales'):
                        store.remove_sales(owner)
                        st.rerun()
            st.caption('Save a CSV to replace this workspace’s current dataset. Only the six required columns are retained, encrypted at rest.')
            with st.form('import',clear_on_submit=True):
                uploaded=st.file_uploader('Sales CSV · up to 5 MB',type='csv')
                save=st.form_submit_button('Save and replace data')
            if save:
                try:
                    if not uploaded: raise ValueError('Choose a file first.')
                    content=uploaded.getvalue()
                    content=validated_csv(content)
                except (csv.Error,ValueError,OverflowError) as exc:
                    st.error(f'Check your CSV. {exc}')
                else:
                    store.save_sales(owner,content)
                    st.rerun()
        else:
            st.caption('Sign in to import and save data.')
    from shopify_sync import panel as shopify_panel
    merchant = bool(owner and st.secrets.get('shopify',{}).get('owner')!=owner)
    if merchant:
        from merchants import merchant_source
        live = merchant_source(st, owner, store)
    else:
        shopify_panel(st, owner, store)
        from shopify_sync import live_source
        live = live_source(st, owner, store)
saved=record['sales'] if owner else None
dataset = live if live is not None else saved
data=read_sales(io.BytesIO(dataset) if dataset is not None else None)
with st.sidebar:
    cat=st.selectbox("Category",['All categories']+sorted(data.Category.unique()))
    if cat!='All categories':data=data[data.Category==cat]
    sku=st.selectbox("Product",['All products']+sorted(data.Product.unique()))
    if sku!='All products':data=data[data.Product==sku]
    if page=='Overview':
        window=st.selectbox("Sales period",['Last 90 days','Last 30 days','Last 7 days','All history'])

st.html('<div class="mini"><span style="background:#103941;color:#70e6bf;padding:0 8px;border-radius:7px">◢</span> Stockarc <small>BY HADI LABS</small></div>')
end=data.Date.max()
if merchant and saved is None and live is None:
    st.info('Showing sample data. Connect Shopify or upload a sales CSV in the sidebar to forecast your own inventory.')
source='Sample data' if saved is None else 'Saved workspace data'
if live is not None:
    source='Shopify · Live session'
    if not merchant and st.secrets['shopify'].get('include_test'):
        st.warning('Development store · Test orders and partial sales for today included.')
    st.caption('Revenue uses current list prices before discounts. It does not represent payments collected.')
st.html(f'<div class="kicker">{source} &nbsp; / &nbsp; Through {end:%b %d, %Y}</div>')
st.title({'Overview':'Inventory overview','Forecast':'Demand forecast','Analytics':'Sales analytics','Reports':'Report center'}.get(page,page))
if data.duplicated(['Product','Date']).any():
    st.warning('Repeated product dates. Sales are added together and the last stock entry is used.')
span=data.groupby('Product').Date.agg(['min','max','nunique'])
if ((span['max']-span['min']).dt.days+1>span['nunique']).any():
    st.warning('Missing dates are excluded from averages. Include zero-sales days for reliable estimates.')
if (span['max']<end).any():st.warning('Latest stock dates differ by product. Check dates before ordering.')
if 'rules' not in st.session_state: st.session_state.rules=tuple(record[k] for k in ('lead','safety','cycle')) if owner else (7,3,14)
lead,safety,cycle=st.session_state.rules
if page=='Inventory health':
    a,b,c=st.columns(3)
    lead=a.number_input('Lead time (days)',1,365,lead,key='lead')
    safety=b.number_input('Safety stock (days)',0,365,safety,key='safety')
    cycle=c.number_input('Order interval (days)',1,365,cycle,key='cycle')
    if owner and (lead,safety,cycle)!=st.session_state.rules:
        store.save_rules(owner,(lead,safety,cycle))
    st.session_state.rules=(lead,safety,cycle)
table=pd.DataFrame([{'Product':n,**plan(g,lead,safety,cycle)} for n,g in data.groupby('Product')]).sort_values('Days left')
urgent=table[table.Action=='Urgent']
due=table[table['Order units']>0]
period=f'{data.Date.min():%d %b %Y} – {end:%d %b %Y}'
if page=='Overview':
    sales=data if window=='All history' else data[data.Date>end-pd.Timedelta(days=int(window.split()[1]))]
    metrics([(f'Revenue · {window.lower()}',f'${sales.Revenue.sum():,.0f}'),('Units sold',f'{sales.Units_Sold.sum():,.0f}'),('On hand now',f'{table["On hand"].sum():,.0f}'),('Products due to reorder',f'{len(due)} / {len(table)}')])
    left,right=st.columns([1.75,1])
    with left,st.container(border=True,key='trend'):
        panel('Sales trend',f'{sales.Date.min():%d %b %Y} – {end:%d %b %Y}')
        mode=st.segmented_control('Measure',['Revenue','Units sold'],default='Revenue',label_visibility='collapsed') or 'Revenue'
        y=sales.groupby('Date')['Revenue' if mode=='Revenue' else 'Units_Sold'].sum()
        fig=go.Figure(go.Scatter(x=y.index,y=y,mode='lines' if len(y)>1 else 'markers',line=dict(color='#008778',width=2),fill='tozeroy',fillcolor='rgba(0,144,119,.09)',name=mode))
        if mode=='Revenue':fig.update_yaxes(tickprefix='$')
        plot(fig,245)
    with right,st.container(border=True,key='alerts'):
        panel('Urgent reorders',f'{len(urgent)} products may run out within {lead} days')
        for _,r in urgent.head(4).iterrows():
            st.html(f"""<div class="rowline"><b>{escape(r.Product)}</b><span class="tag">{r['Days left']:.1f} days left</span></div>""")
        if urgent.empty:st.info('No urgent items under current settings.')
        st.button('Review inventory',type='primary',icon=':material/arrow_forward:',on_click=nav,args=('Inventory health',),width='stretch')
    with st.container(border=True,key='plan'):
        panel('Reorder queue',f'{lead} days lead time · {safety} days safety stock · {cycle} days between orders')
        if due.empty:st.caption('No orders suggested.')
        else:st.dataframe(due[['Product','Action','On hand','Days left','Reorder point','Order units']],hide_index=True,width='stretch')
    with st.expander('Sales records for selected period'):st.dataframe(sales,hide_index=True)
elif page=='Analytics':
    st.caption(period)
    grouped=data.groupby('Product')[['Revenue','Units_Sold']].sum().join(table.set_index('Product')['On hand'])
    metrics([('Best seller',grouped.Units_Sold.idxmax()),('Lowest stock',table['On hand'].min()),('Products',len(grouped))])
    with st.container(border=True,key='chart'):
        field=st.selectbox('Compare by',['Revenue','Units_Sold','On hand'],format_func=lambda v:v.replace('_',' '))
        s=grouped[field].nlargest(20).sort_values()
        panel('Product ranking','Top 20 products or fewer · USD for revenue')
        plot(go.Figure(go.Bar(x=s,y=s.index,orientation='h',marker_color='#07877b',name=field)),max(230,len(s)*27))
    daily=data.groupby('Date')[['Revenue','Units_Sold']].sum()
    st.subheader('Daily sales')
    st.line_chart(daily,y=st.radio('Trend',['Revenue','Units_Sold'],horizontal=True),color='#008778')
    st.dataframe(grouped)
elif page=='Inventory health':
    metrics([('Urgent',len(urgent)),('Due to reorder',len(due)),('Suggested units',f'{due["Order units"].sum():,}')])
    st.caption('Uses latest stock and up to 28 recorded sales days. Suggested units cover lead time, safety stock and one order interval. Check open orders and supplier pack sizes before buying.')
    choice=st.pills('Action',['All','Urgent','Reorder','Monitor','Review demand'],default='All')
    view=table if not choice or choice=='All' else table[table.Action==choice]
    st.dataframe(view,hide_index=True,width='stretch',height='auto')
    st.caption('Urgent items may run out before delivery. Blank days left means no recent sales. No orders are placed.')
    csv_button('Export selected plan',view,'stockarc-plan.csv')
else:
    if page=='Reports':
        st.caption(f'{period} · All records matching your sidebar filters')
        st.subheader('Inventory summary')
        a,b=st.columns(2)
        with a:
            report=generate_pdf_report(data.Units_Sold.sum(),data.Revenue.sum(),table['On hand'].min(),data.groupby('Product').Units_Sold.sum().idxmax())
            st.download_button('Summary PDF',report,'stockarc-summary.pdf','application/pdf',icon=':material/download:')
        with b:csv_button('Sales and stock CSV',data,'stockarc-sales.csv')
        st.divider()
        st.subheader('Forecast export')
    a,b=st.columns([2,1])
    name=a.selectbox('Forecast product',data.Product.unique())
    days=b.selectbox('Horizon (days)',[7,30,90])
    g=data[data.Product==name]
    if g.Date.nunique()<5:
        st.warning('Add at least five distinct dates for this product to forecast demand.')
        st.stop()
    future,model,error,n=predict(g,days)
    values=future['Predicted Units Sold']
    if page=='Forecast':
        metrics([('Expected units',f'{values.sum():,.0f}'),('Units per day',f'{values.mean():,.1f}'),('Mean absolute error','Unavailable' if error is None else f'{error:.2f} / day')])
        with st.container(border=True,key='chart'):
            panel('Actual and projected sales',model)
            past=g.groupby('Date').Units_Sold.sum().tail(35)
            fig=go.Figure(go.Scatter(x=past.index,y=past,mode='lines',name='Recorded',line_color='#173c54'))
            fig.add_scatter(x=pd.to_datetime(future.Day),y=values,mode='lines',name='Forecast',line=dict(color='#008778',dash='dash',width=3))
            plot(fig)
        st.caption(f'Error is the average absolute miss on {n} withheld days.' if error is not None else 'Insufficient consecutive history for an error estimate.')
        st.dataframe(future,hide_index=True,width='stretch')
    csv_button('Download forecast CSV',future.assign(Product=name),'stockarc-forecast.csv')
