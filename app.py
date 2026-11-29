import csv
import io
import json
from pathlib import Path
import streamlit as st
import pandas as pd
from scheduler import solve, validate, prepare, DAYS, HOURS

st.set_page_config(page_title='University Timetable Planner', layout='wide')
st.title('University Timetable Planner')
st.caption('Conflict graph · priority queue · greedy backtracking · local search')
example=json.loads(Path(__file__).with_name('example.json').read_text())
with st.sidebar:
    st.header('Search settings')
    attempts=st.slider('Search attempts',1,40,12)
    seconds=st.slider('Time budget (seconds)',1,60,15)
    seed=st.number_input('Random seed',value=42,step=1)
    upload=st.file_uploader('Load a configuration JSON',type=['json'])
    st.download_button('Download sample configuration',json.dumps(example,indent=2),'example.json')
try:
    base=json.load(upload) if upload else example
    prepare(base)
except (ValueError,KeyError,TypeError) as e:
    st.error(f'Invalid configuration: {e}'); st.stop()
import hashlib
key=hashlib.sha256(json.dumps(base,sort_keys=True).encode()).hexdigest()[:12]
st.header('1. Configure timetable')
a,b=st.columns(2)
with a:
    st.subheader('Branches')
    branches=st.data_editor(pd.DataFrame(list(base['branches'].items()),columns=['Branch','Students']),num_rows='dynamic',key='branches'+key,hide_index=True,use_container_width=True)
with b:
    st.subheader('Classrooms')
    rooms=st.data_editor(pd.DataFrame(list(base['rooms'].items()),columns=['Room','Seats']),num_rows='dynamic',key='rooms'+key,hide_index=True,use_container_width=True)
st.subheader('Courses')
st.caption('Separate multiple branches and optional student IDs with commas. Leave enrolment blank to use the sum of participating branch sizes. Shared courses are entered only once.')
rows=[{'Course':c['name'],'Branches':', '.join(c['branches']),'Hours':c['hours'],'Enrolment':c.get('students'),'Student IDs':', '.join(map(str,c.get('student_ids',[])))} for c in base['courses']]
course_rows=st.data_editor(pd.DataFrame(rows),num_rows='dynamic',hide_index=True,use_container_width=True,key='courses'+key,column_config={'Hours':st.column_config.NumberColumn(min_value=1,step=1),'Enrolment':st.column_config.NumberColumn(min_value=1,step=1)})
x,y=st.columns(2)
with x: days=st.multiselect('Working days',DAYS,default=[d for d in base.get('days',DAYS) if d in DAYS],key='days'+key)
with y: hours=st.multiselect('Lecture start times (24-hour clock)',[h for h in range(7,21) if h not in (12,13)],default=base.get('hours',HOURS),key='hours'+key)
st.caption('Each lecture lasts one hour. Lunch is always blocked from 12:00 to 14:00.')
def number(v):
    if pd.isna(v) or float(v)!=int(v): raise ValueError('Counts and hours must be whole numbers.')
    return int(v)
def mapping(df,name,count):
    out={}
    for _,r in df.iterrows():
        if pd.isna(r[name]) or not str(r[name]).strip(): raise ValueError(f'Missing {name}.')
        n=str(r[name]).strip()
        if n in out: raise ValueError(f'Duplicate name: {n}')
        out[n]=number(r[count])
    return out
try:
    config={'branches':mapping(branches,'Branch','Students'),'rooms':mapping(rooms,'Room','Seats'),'days':days,'hours':sorted(hours),'courses':[]}
    for _,r in course_rows.iterrows():
        if pd.isna(r['Course']) or pd.isna(r['Branches']): raise ValueError('Every course needs a name and branches.')
        c={'name':str(r['Course']).strip(),'branches':[v.strip() for v in str(r['Branches']).split(',') if v.strip()],'hours':number(r['Hours'])}
        if not pd.isna(r['Enrolment']): c['students']=number(r['Enrolment'])
        if not pd.isna(r['Student IDs']): c['student_ids']=[v.strip() for v in str(r['Student IDs']).split(',') if v.strip()]
        config['courses'].append(c)
    info,graph,slots=prepare(config)
except (ValueError,KeyError,TypeError) as e:
    st.warning(str(e)); st.stop()
st.download_button('Save current configuration',json.dumps(config,indent=2),'configuration.json')
if st.button('Generate timetable',type='primary'):
    with st.spinner('Searching for a valid timetable…'):
        st.session_state['result']=solve(config,attempts=attempts,seed=int(seed),seconds=seconds)
        st.session_state['result_config']=config
result=st.session_state.get('result')
if result is None: st.stop()
if st.session_state['result_config']!=config:
    st.info('Configuration changed. Generate a new timetable to view updated results.'); st.stop()
if result['status']!='valid':
    st.error('No feasible timetable exists.' if result['status']=='infeasible' else 'Search budget exhausted. Increase the time budget or search attempts; infeasibility has not been proven.'); st.stop()
schedule=result['schedule']; q=result['quality']; errors=validate(config,schedule)
st.header('2. Generated timetable')
st.success('All hard constraints passed.' if not errors else str(errors))
cols=st.columns(4)
for col,label,val in zip(cols,['Unique lectures','Branch gap slots','Same-day repeats','Seat utilisation'],[len(schedule),q['gaps'],q['same_day_repeats'],str(q['seat_utilisation'])+'%']): col.metric(label,val)
branch_tab,room_tab,master_tab,stats_tab=st.tabs(['Branch timetable','Classroom timetable','Master timetable','Algorithm statistics'])
def table(filter_fn,formatter):
    display_hours=sorted(set(hours)|{12})
    grid=pd.DataFrame('',index=[f'{h:02}:00–{(14 if h==12 else h+1):02}:00' for h in display_hours],columns=days)
    for d in days:
        grid.loc['12:00–14:00',d]='LUNCH'
    for a in schedule:
        if filter_fn(a):
            idx=f"{a['hour']:02}:00–{a['hour']+1:02}:00"; d=a['day']; s=formatter(a)
            grid.loc[idx,d]=(grid.loc[idx,d]+' | ' if grid.loc[idx,d] else '')+s
    st.dataframe(grid,use_container_width=True)
    return grid
with branch_tab:
    branch=st.selectbox('Branch',list(config['branches']))
    g=table(lambda a:branch in info[a['course']]['branches'],lambda a:f"{a['course']} ({a['room']})")
    st.download_button('Download branch CSV',g.to_csv(),f'{branch}_timetable.csv')
with room_tab:
    room=st.selectbox('Room',list(config['rooms']))
    g=table(lambda a:a['room']==room,lambda a:a['course'])
    st.download_button('Download room CSV',g.to_csv(),f'{room}_timetable.csv')
with master_tab:
    table(lambda a:True,lambda a:f"{a['room']}: {a['course']}")
    records=[dict(**a,branches=', '.join(sorted(info[a['course']]['branches'])),students=info[a['course']]['students']) for a in schedule]
    st.download_button('Download all lectures CSV',pd.DataFrame(records).to_csv(index=False),'master_timetable.csv')
    st.download_button('Download full result JSON',json.dumps(result,indent=2),'result.json')
with stats_tab:
    st.json(q)
    st.write(f"Search nodes: {result['nodes']} · successful attempts: {result['successful_attempts']} · conflict graph edges: {sum(map(len,graph.values()))//2}")
    st.dataframe(pd.DataFrame([{'Course':c,'Conflicts':len(n),'Eligible rooms':', '.join(info[c]['rooms'])} for c,n in graph.items()]),hide_index=True,use_container_width=True)
