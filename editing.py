"""Conflict-aware manual editing; incomplete timetables are permitted."""
from scheduler import prepare, validate, span
from collections import Counter

class ScheduleEditor:
    def __init__(self, config, schedule=()):
        self.config=config; self.courses,self.graph,self.slots=prepare(config)
        self.schedule=[dict(a) for a in schedule]; self.history=[]
        counts=Counter()
        for a in self.schedule: counts[a['course']]+=self.courses[a['course']]['duration']
        errors=validate(config,self.schedule)
        missing={f'{c}: {counts[c]} of {v["hours"]} hours' for c,v in self.courses.items() if counts[c]<v['hours']}
        if any(e not in missing for e in errors): raise ValueError('\n'.join(e for e in errors if e not in missing))
    def availability(self, course, day, hour, index=None):
        if (day,hour) not in self.courses[course]['starts']:
            reason='Session crosses closed hours, lunch or Friday noon'
            return [reason], {r:[reason] for r in self.config['rooms']}
        info=self.courses[course]; other=[a for i,a in enumerate(self.schedule) if i!=index]
        simultaneous=[a for a in other if span(a['day'],a['hour'],self.courses[a['course']]['duration']) & span(day,hour,info['duration'])]
        conflicts=[a['course'] for a in simultaneous if a['course'] in self.graph[course] | {course}]
        if sum(a['course']==course for a in other)*info['duration']>=info['hours']: conflicts.append('Weekly lecture requirement already met')
        rooms={}
        for r,cap in sorted(self.config['rooms'].items(),key=lambda x:x[1]):
            reasons=[]
            if r not in info['rooms']: reasons.append('Incompatible room type, equipment or capacity')
            if cap<info['students']: reasons.append(f'Capacity {cap} < {info["students"]}')
            reasons.extend('Occupied by '+a['course'] for a in simultaneous if a['room']==r)
            rooms[r]=reasons
        return conflicts,rooms
    def place(self,course,day,hour,room,index=None):
        conflicts,rooms=self.availability(course,day,hour,index)
        if room not in rooms: raise ValueError('Unknown classroom')
        if conflicts or rooms[room]: raise ValueError('; '.join(conflicts+rooms[room]))
        self.history.append([dict(a) for a in self.schedule]); a=dict(course=course,day=day,hour=hour,room=room)
        if index is None: self.schedule.append(a)
        else: self.schedule[index]=a
    def remove(self,index):
        self.history.append([dict(a) for a in self.schedule]); self.schedule.pop(index)
    def undo(self):
        if self.history: self.schedule=self.history.pop(); return True
        return False
    def remaining(self):
        counts=Counter()
        for a in self.schedule: counts[a['course']]+=self.courses[a['course']]['duration']
        return {c:v['hours']-counts[c] for c,v in self.courses.items() if counts[c]<v['hours']}
