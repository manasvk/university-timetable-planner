"""Conflict-aware manual editing; incomplete timetables are permitted."""
from scheduler import TEACHING_END, clock, conflicting_groups, faculty_names, num, prepare, span, teaching_time, validate
from collections import Counter

class ScheduleEditor:
    def __init__(self, config, schedule=()):
        self._set_config(config)
        self.schedule=[dict(a) for a in schedule]; self.history=[]
        counts=Counter()
        for a in self.schedule:
            if a['course'] in self.courses:
                counts[a['course']] += self.courses[a['course']]['duration']
        errors=validate(config,self.schedule)
        missing={f'{c}: {num(counts[c])} of {v["hours"]} hours' for c,v in self.courses.items() if counts[c]<v['hours']}
        if any(e not in missing for e in errors): raise ValueError('\n'.join(e for e in errors if e not in missing))

    def _set_config(self, config):
        self.courses, self.graph, self.slots = prepare(config)
        self.config = config
        self.open_time = teaching_time(config)
        self.teachers = faculty_names(config)

    def _remember(self):
        self.history.append((self.config, [dict(assignment) for assignment in self.schedule]))

    def preview_course(self, course):
        config = dict(self.config, courses=[*self.config['courses'], dict(course)])
        return ScheduleEditor(config, self.schedule)

    def add_course(self, course, day, hour, room):
        preview = self.preview_course(course)
        preview.place(course['name'], day, hour, room)
        self._remember()
        self._set_config(preview.config)
        self.schedule = preview.schedule

    def overlapping(self, course, day, hour, index=None):
        proposed = span(day, hour, self.courses[course]['duration'])
        return [(i, a) for i, a in enumerate(self.schedule)
                if i != index and a['day'] == day
                and span(day, a['hour'], self.courses[a['course']]['duration']) & proposed]

    def move_blockers(self, index, day, hour, room):
        course = self.schedule[index]['course']
        conflicts = self.graph[course] | {course}
        return [i for i, a in self.overlapping(course, day, hour, index)
                if a['room'] == room or a['course'] in conflicts]

    def preview_moves(self, moves, pending=()):
        """Check replacements together, ignoring meetings still being rescheduled."""
        excluded = set(moves) | set(pending)
        draft = ScheduleEditor(self.config, [a for i, a in enumerate(self.schedule) if i not in excluded])
        for index, (day, hour, room) in moves.items():
            draft.place(self.schedule[index]['course'], day, hour, room)
        return draft

    def rearrange(self, moves):
        self.preview_moves(moves)
        self._remember()
        for index, (day, hour, room) in moves.items():
            self.schedule[index] = dict(self.schedule[index], day=day, hour=num(hour), room=room)

    def availability(self, course, day, hour, index=None, *, detailed=False):
        info = self.courses[course]
        proposed = span(day, hour, info['duration'])
        conflicts = []
        if (day, hour) not in info['starts']:
            if float(info['duration']).is_integer() and hour % 1:
                conflicts.append('Sessions lasting whole hours start on the hour.')
            closed = sorted(proposed - self.open_time)
            if closed:
                _, start = closed[0]
                if day.lower() in ('fri', 'friday') and start >= 12:
                    reason = f'Friday teaching ends at 12:00. This session reaches {clock(start)}.'
                elif start >= TEACHING_END:
                    reason = f'Teaching ends at {clock(TEACHING_END)}. This session would finish at {clock(hour + info["duration"])}.'
                elif 12 <= start < 14:
                    reason = f'This session reaches the lunch break at {clock(start)}.'
                else:
                    reason = f'{day} at {clock(start)} is outside configured teaching hours.'
                conflicts.append(reason)

        other = [a for i, a in enumerate(self.schedule) if i != index]
        simultaneous = [a for _, a in self.overlapping(course, day, hour, index)]
        rooms = {r: [] for r in sorted(self.config['rooms'], key=self.config['rooms'].get)}
        for room, reasons in rooms.items():
            cap = self.config['rooms'][room]
            kind = self.config.get('room_types', {}).get(room, 'classroom')
            if kind != info['room_type']:
                reasons.append(f'Requires a {info["room_type"]} room. This is a {kind}.')
            if room not in info['allowed_rooms']:
                reasons.append('This room is outside the allowed room list.')
            if cap < info['students']:
                reasons.append(f'{cap} seats for {info["students"]} students.')

        for a in simultaneous:
            name, room = a['course'], a['room']
            placed = self.courses[name]
            interval = f'{clock(a["hour"])}–{clock(a["hour"] + placed["duration"])}'
            session = f'{name} in {room} ({interval})'
            rooms[room].append(f'Occupied by {session if detailed else name}')
            if name not in self.graph[course] and name != course:
                continue
            if not detailed:
                conflicts.append(name)
            else:
                overlap = conflicting_groups(info, placed)
                cohorts = ', '.join(sorted({cohort for cohort, _ in overlap}))
                if cohorts:
                    conflicts.append(f'Student conflict for {cohorts}: {session}')
                if info['student_ids'] & placed['student_ids']:
                    conflicts.append(f'Shared enrolled students: {session}')
            for key in sorted(info['faculty'] & placed['faculty']):
                conflicts.append(f'{self.teachers[key]} is already teaching {session if detailed else name}')
        if sum(a['course'] == course for a in other) * info['duration'] >= info['hours']:
            conflicts.append('Weekly lecture requirement already met'
                             + (f' ({info["hours"]:g} hours). Edit an existing meeting to move it.' if detailed else ''))
        return conflicts, rooms
    def place(self,course,day,hour,room,index=None):
        conflicts,rooms=self.availability(course,day,hour,index,detailed=True)
        if room not in rooms: raise ValueError('Unknown classroom')
        if conflicts or rooms[room]: raise ValueError('; '.join(conflicts+rooms[room]))
        self._remember(); a=dict(course=course,day=day,hour=num(hour),room=room)
        if index is None:
            self.schedule.append(a)
        else:
            if 'meeting_id' in self.schedule[index]:
                a['meeting_id'] = self.schedule[index]['meeting_id']
            self.schedule[index]=a
    def remove(self,index):
        self._remember(); self.schedule.pop(index)
    def undo(self):
        if not self.history:
            return False
        config, schedule = self.history.pop()
        if config is not self.config:
            self._set_config(config)
        self.schedule = schedule
        return True
    def remaining(self):
        counts=Counter()
        for a in self.schedule: counts[a['course']]+=self.courses[a['course']]['duration']
        return {c:num(v['hours']-counts[c]) for c,v in self.courses.items() if counts[c]<v['hours']}
