import json,math,sys
from pathlib import Path
x=json.loads(Path(sys.argv[1]).read_text()); m=x['source_metadata']; x['branches']={b:n for b,n in x['branches'].items() if 'MTech' not in b}; x['groups']={b:{'A':n//2,'B':n-n//2} for b,n in x['branches'].items()}; x['room_types']={r:'classroom' for r in x['rooms']};
# Room IDs are extracted; equipment mapping is provisional, not sourced.
for r in m['specialised_rooms_not_schedulable']: x['rooms'][r]=40; x['room_types'][r]='lab'
x['courses']=[]; m['course_catalog']=[c for c in m['course_catalog'] if set(c['branches'])<=x['branches'].keys()]; m['pdfs']=[p for p in m['pdfs'] if 'MTech' not in p]; m['assumptions']=['40 students per cohort; two assumed groups A/B of 20; all capacities provisional.','Lab IDs are source-derived; lab equipment suitability is unverified. Generic lab eligibility is provisional; restrict allowed_rooms before operational use.','Lecture/tutorial/practical hours from stored L-T-P-C. Practical blocks of 2–4 hours, except Life Skills rounded to 2 hours and Mini Project provisionally allocated 2 classroom hours as in original dataset.','Electives treated conservatively; actual registrations and section sizes unknown. Friday ends at noon.']; m.pop('specialised_rooms_not_schedulable',None)
for c in m['course_catalog']:
    name=c['code']+' '+c['title']; bs=c['branches']; l=c['ltpc']; suffix=' (Y2)' if any(b.startswith('Y2') for b in bs) and any(t['code']==c['code'] and any(b.startswith('Y1') for b in t['branches']) for t in m['course_catalog']) else ''; name+=suffix
    def add(label,branches,h,**kw): x['courses'].append(dict(name=name+label,branches=branches,hours=h,**kw))
    if l['lecture']:add(' [Lecture]',bs,int(l['lecture']))
    if c['code'] in ('ADAN1100','ACOD310'):add(' [Activity]',bs,2);continue
    for b in bs:
        for g in x['groups'][b]:
            if l['tutorial']:add(f' [Tutorial {b}-{g}]',[b],int(l['tutorial']),groups={b:[g]})
            if l['practical']:
                h=math.ceil(l['practical']);add(f' [Lab {b}-{g}]',[b],h,duration=h,room_type='lab',groups={b:[g]})
Path('btech_university.json').write_text(json.dumps(x,indent=2))
