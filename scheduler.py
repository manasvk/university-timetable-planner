"""Constraint scheduling with a group and faculty conflict graph and contiguous sessions.

Time is tracked in half hours so that 80-minute (1.5 hour) sessions can be placed.
"""
from collections import defaultdict, Counter
from itertools import combinations
import heapq, random, re, time
DAYS=['Monday','Tuesday','Wednesday','Thursday','Friday']
HOURS=[9,10,11,14,15,16]
TEACHING_END = 20

def teaching_hours(config):
    return sorted(h for h in config.get('hours', HOURS) if h < TEACHING_END)

def slots_for(config):
    return [(d,h) for d in config.get('days',DAYS) for h in teaching_hours(config) if not (d.lower() in ('fri','friday') and h>=12)]
def num(x):
    """Keep whole numbers as int so saved files stay as before; 1.5 stays 1.5."""
    x=float(x); return int(x) if x.is_integer() else x

def clock(hour):
    minutes = round(hour * 60)
    return f'{minutes // 60:02}:{minutes % 60:02}'
def span(day,h,duration): return {(day,num(h+i/2)) for i in range(int(round(duration*2)))}
def teaching_time(config): return set().union(*(span(d,h,1) for d,h in slots_for(config)))

def display_hours(config):
    """Half-hour rows for teaching windows and the lunch break."""
    return sorted({h + offset for h in teaching_hours(config) for offset in (0, .5)}
                  | {12, 12.5, 13, 13.5})

def starts_for(config,duration):
    """Whole-hour sessions start on the hour; fractional sessions may also start on the half hour."""
    open_time=teaching_time(config); days=config.get('days',DAYS)
    times=slots_for(config) if float(duration).is_integer() else sorted(open_time,key=lambda x:(days.index(x[0]),x[1]))
    return [(d,h) for d,h in times if span(d,h,duration)<=open_time]
def faculty_key(name):
    """'Prof. K. Ravi Kumar', 'prof k ravi kumar' and 'K Ravi Kumar' are one person."""
    key=re.sub(r'^\s*(?:(?:prof|professor|dr|mr|mrs|ms)\b\.?\s*)+','',str(name).lower())
    return ' '.join(re.sub(r'[.\s]+',' ',key).split())
def faculty_names(config):
    """Map each faculty key to the first spelling used in the configuration."""
    names={}
    for c in config['courses']:
        for f in c.get('faculty',[]):
            if faculty_key(f): names.setdefault(faculty_key(f),f.strip())
    return names
def series_name(name):
    """Combine lecture blocks of different lengths within each lecture group."""
    return re.sub(r' \[(Lecture(?: G\d+)?) \d+\]$', r' [\1]', name)

def offering_name(name):
    return re.sub(r' \[(?:Lecture|Tutorial|Lab)(?: [^\]]+)?\]$', '', name)

def conflicting_groups(first, second):
    shared = first['audience'] & second['audience']
    if first['offering'] == second['offering']:
        return shared
    choices = first['elective_groups']
    other_choices = second['elective_groups']
    return {(cohort, group) for cohort, group in shared
            if cohort not in choices or choices[cohort] != other_choices.get(cohort)}

def parallel_partners(courses, graph):
    """Prefer shared slots for elective alternatives or separate groups of a cohort."""
    partners = {name: set() for name in courses}
    for a, b in combinations(courses, 2):
        first, second = courses[a], courses[b]
        shared_cohorts = first['branches'] & second['branches']
        if not shared_cohorts or b in graph[a] or len(set(first['rooms']).union(second['rooms'])) < 2:
            continue
        options = any(c in first['elective_groups'] and
                      first['elective_groups'][c] == second['elective_groups'].get(c) for c in shared_cohorts)
        separate_sections = (first['activity'] == second['activity'] and first['activity'] in ('lab', 'tutorial')
                             and first['audience'].isdisjoint(second['audience']))
        if options or separate_sections:
            partners[a].add(b)
            partners[b].add(a)
    return partners

def prepare(config):
    branches,rooms,rows=(config[k] for k in ('branches','rooms','courses'))
    if not branches or not rooms or not rows: raise ValueError('Empty configuration')
    for m in (branches,rooms):
        if any(not k.strip() or type(v)!=int or v<=0 for k,v in m.items()): raise ValueError('Invalid name or count')
    days=config.get('days',DAYS); hours=config.get('hours',HOURS)
    if not days or not hours or len(set(days))!=len(days) or len(set(hours))!=len(hours) or any(type(h)!=int or not 0<=h<=23 or 12<=h<14 for h in hours): raise ValueError('Invalid teaching hours')
    slots=slots_for(config); types=config.get('room_types',{}); groups=config.get('groups',{}); by={}
    for b,g in groups.items():
        if b not in branches or not g or any(type(n)!=int or n<=0 for n in g.values()) or sum(g.values())!=branches[b]: raise ValueError('Group counts must sum to branch size: '+b)
    for c in rows:
        name=c['name']; bs=set(c['branches']); n=c['hours']; duration=c.get('duration',1); kind=c.get('room_type','classroom'); selected=c.get('groups',{})
        teachers=c.get('faculty',[])
        if not isinstance(teachers,list) or not all(isinstance(f,str) for f in teachers): raise ValueError('Faculty must be a list of names: '+name)
        if not name or name in by or not bs or not bs<=branches.keys() or type(n) not in (int,float) or type(duration) not in (int,float) or n<.5 or duration<.5 or duration*2%1 or n%duration: raise ValueError('Invalid course/session: '+name)
        electives = c.get('elective_cohorts', [])
        if not isinstance(electives, list) or any(not isinstance(b, str) or b not in bs for b in electives):
            raise ValueError('Elective cohorts must be a list of participating cohorts: ' + name)
        choices = c.get('elective_groups', {})
        if not isinstance(choices, dict) or any(
                b not in bs or not isinstance(group, str) or not group.strip() for b, group in choices.items()):
            raise ValueError('Elective groups must map participating cohorts to non-empty group names: ' + name)
        if not set(selected)<=bs: raise ValueError('Invalid group branch: '+name)
        audience=set(); count=0
        for b in bs:
            g=groups.get(b,{'All':branches[b]}); chosen=selected.get(b,list(g))
            if not chosen or not set(chosen)<=g.keys(): raise ValueError('Unknown group: '+name)
            audience.update((b,k) for k in chosen); count+=sum(g[k] for k in set(chosen))
        count=c.get('students',count); ids=set(c.get('student_ids',[]))
        if type(count)!=int or count<=0 or count<len(ids): raise ValueError('Invalid enrolment: '+name)
        allowed=set(c.get('allowed_rooms',rooms)); eligible=sorted([r for r in rooms if r in allowed and rooms[r]>=count and types.get(r,'classroom')==kind],key=lambda r:(rooms[r],r))
        starts=starts_for(config,duration)
        if not eligible or not starts: raise ValueError('No suitable room or contiguous time for '+name)
        offering = offering_name(name)
        activity = name[len(offering) + 2:].split(' ', 1)[0].rstrip(']').lower() if offering != name else ''
        by[name]=dict(branches=bs,audience=audience,hours=n,duration=duration,students=count,student_ids=ids,faculty={faculty_key(f) for f in teachers if faculty_key(f)},rooms=eligible,starts=starts,room_type=kind,
                      elective_cohorts=set(electives), elective_groups={b: g.strip().casefold() for b, g in choices.items()},
                      offering=offering,activity='lab' if kind=='lab' else activity,allowed_rooms=allowed)
    # Keep saved timetables with the original elective flags compatible. Once a
    # cohort uses named groups, only its explicit group assignments allow overlaps.
    grouped_cohorts = set().union(*(row['elective_groups'] for row in by.values()))
    for row in by.values():
        row['elective_groups'].update(dict.fromkeys(row['elective_cohorts'] - grouped_cohorts, ''))
    graph={c:set() for c in by}
    for a,b in combinations(by,2):
        if conflicting_groups(by[a], by[b]) or by[a]['student_ids']&by[b]['student_ids'] or by[a]['faculty']&by[b]['faculty']: graph[a].add(b);graph[b].add(a)
    for g in set().union(*(v['audience'] for v in by.values())):
        required = 0
        elective_load = defaultdict(Counter)
        for v in by.values():
            if g in v['audience']:
                if g[0] in v['elective_groups']:
                    elective_load[v['elective_groups'][g[0]]][v['offering']] += v['hours']
                else:
                    required += v['hours']
        if required + sum(max(load.values()) for load in elective_load.values()) > len(slots):
            raise ValueError('Too many hours for '+str(g))
    for key,teacher in faculty_names(config).items():
        load=sum(v['hours'] for v in by.values() if key in v['faculty'])
        if load>len(slots): raise ValueError(f'Too many hours for {teacher}: {num(load)} needed, {len(slots)} available in the week')
    return by,graph,slots

def quality(config,schedule):
    courses,graph,_=prepare(config)
    partners = parallel_partners(courses, graph)
    daily=defaultdict(set); cd=Counter(); waste=seats=0
    starts = defaultdict(set)
    parallel = 0
    for a in schedule:
        name=a['course']; c=courses[name]; d,h,r=a['day'],a['hour'],a['room']; dur=c['duration']; cd[series_name(name),d]+=1; seats+=config['rooms'][r]*dur; waste+=(config['rooms'][r]-c['students'])*dur
        parallel += len(starts[d,h] & partners[name])
        starts[d,h].add(name)
        for g in c['audience']: daily[g,d].update(t for _,t in span(d,h,dur))
    open_time=teaching_time(config)
    gaps=num(sum(min(hs)<t<max(hs) and t not in hs for (g,d),hs in daily.items() if hs for dd,t in open_time if dd==d)/2); repeats=sum(max(0,n-1) for n in cd.values()); days=config.get('days',DAYS)
    imbalance=sum((len(daily[g,d])/2-sum(c['hours'] for c in courses.values() if g in c['audience'])/len(days))**2 for g in set().union(*(c['audience'] for c in courses.values())) for d in days)
    return dict(parallel_pairs=parallel,gaps=gaps,same_day_repeats=repeats,imbalance=round(imbalance,2),unused_seats=num(waste),seat_utilisation=round(100*(1-waste/seats),1) if seats else 0,score=round(5*gaps+12*repeats+2*imbalance+.03*waste,2))
def validate(config,schedule):
    courses,graph,slots=prepare(config); errors=[]; occupied=defaultdict(set); used=set(); counts=Counter(); names=faculty_names(config)
    for a in schedule:
        c,d,h,r=(a[k] for k in ('course','day','hour','room'))
        if c not in courses or r not in config['rooms'] or (d,h) not in courses[c]['starts']: errors.append(f'Invalid assignment: {a}');continue
        v=courses[c]; counts[c]+=v['duration']
        if r not in v['rooms']: errors.append(f'Room type/capacity violation: {a}')
        for s in span(d,h,v['duration']):
            if (*s,r) in used: errors.append(f'Room collision: {a}')
            if occupied[s]&(graph[c]|{c}):
                errors.append(f'Course collision: {a}')
                for key in sorted(v['faculty']):
                    if any(key in courses[other]['faculty'] for other in occupied[s]): errors.append(f'Faculty collision: {names[key]} at {a}')
            used.add((*s,r));occupied[s].add(c)
    for c,v in courses.items():
        if counts[c]!=v['hours']: errors.append(f'{c}: {num(counts[c])} of {v["hours"]} hours')
    return errors

def solve(config,attempts=12,node_limit=15000,seed=42,seconds=15):
    courses,graph,slots=prepare(config); rng=random.Random(seed); deadline=time.monotonic()+seconds; best=None; best_rank=None; nodes=completed=0; proven=False
    partners = parallel_partners(courses, graph)
    # Place corresponding electives close together in the search order. Waiting
    # until all the other classes are placed can leave no shared slot.
    aligned_choices = {name: {other for other in peers
                              if courses[name]['audience'] == courses[other]['audience']
                              and courses[name]['duration'] == courses[other]['duration']
                              and courses[name]['activity'] == courses[other]['activity']}
                       for name, peers in partners.items()}
    bit={s:1<<i for i,s in enumerate(sorted(teaching_time(config)))}
    times={c:[(d,h,sum(bit[s] for s in span(d,h,v['duration']))) for d,h in v['starts']] for c,v in courses.items()}
    rooms={c:tuple(v['rooms']) for c,v in courses.items()}; conflicts={c:graph[c]|{c} for c in courses}
    for attempt in range(attempts):
        if time.monotonic()>=deadline: break
        busy=dict.fromkeys(courses,0); used=dict.fromkeys(config['rooms'],0); daily=defaultdict(Counter); cd=Counter(); remaining={c:int(v['hours']//v['duration']) for c,v in courses.items()}; schedule=[]; local=0; cutoff=False
        starts = defaultdict(set)
        def search():
            nonlocal local,cutoff
            if not any(remaining.values()): return True
            if local>=node_limit or time.monotonic()>=deadline: cutoff=True;return False
            local+=1; heap=[]; free={}
            for c,n in remaining.items():
                if not n: continue
                distinct=total=0
                can_align = False
                aligned = aligned_choices[c]
                for d,h,m in times[c]:
                    if busy[c]&m: continue
                    key=(rooms[c],m)
                    if key not in free: free[key]=sum(not used[r]&m for r in rooms[c])
                    if free[key]:
                        distinct+=1; total+=free[key]
                        if aligned and not can_align:
                            can_align = not aligned.isdisjoint(starts.get((d,h), ()))
                if distinct<n:return False
                priority = 2
                if attempt % 3 != 2:
                    priority = 0 if can_align else 1 if any(remaining[other] for other in aligned) else 2
                heapq.heappush(heap,(priority,distinct-n,total,-len(graph[c]),-courses[c]['duration'],rng.random(),c))
            c=heapq.heappop(heap)[-1];v=courses[c];series=series_name(c)
            options=[(d,h,r,m) for d,h,m in times[c] if not busy[c]&m for r in rooms[c] if not used[r]&m]
            def rank(p):
                d,h,r,_=p
                parallel = len(partners[c].intersection(starts.get((d,h), ())))
                cost = 12*cd[series,d]+.03*(config['rooms'][r]-v['students'])+sum(len(daily[g,d]) for g in v['audience'])+rng.random()*(1+attempt%5*3)
                return -parallel, cost
            for d,h,r,m in sorted(options,key=rank):
                before=[(o,busy[o]) for o in conflicts[c]]
                for o in conflicts[c]: busy[o]|=m
                used[r]|=m; halves=[t for _,t in span(d,h,v['duration'])]
                for g in v['audience']: daily[g,d].update(halves)
                cd[series,d]+=1;remaining[c]-=1;schedule.append(dict(course=c,day=d,hour=h,room=r))
                starts[d,h].add(c)
                if search():return True
                starts[d,h].remove(c)
                schedule.pop();remaining[c]+=1;cd[series,d]-=1;used[r]^=m
                for o,old in before: busy[o]=old
                for g in v['audience']:
                    for t in halves:
                        daily[g,d][t]-=1
                        if not daily[g,d][t]:del daily[g,d][t]
                if cutoff:return False
            return False
        ok=search();nodes+=local
        if ok:
            completed+=1
            metrics = quality(config,schedule)
            candidate_rank = (-metrics['parallel_pairs'], metrics['score'])
            if best_rank is None or candidate_rank < best_rank:
                best, best_rank = list(schedule), candidate_rank
        elif not cutoff:proven=True;break
    if best is None:return dict(status='infeasible' if proven else 'search_limit',schedule=[],nodes=nodes,successful_attempts=completed)
    best.sort(key=lambda a:(config.get('days',DAYS).index(a['day']),a['hour'],a['room']))
    assert not validate(config,best)
    return dict(status='valid',schedule=best,quality=quality(config,best),nodes=nodes,successful_attempts=completed)
