"""Turn a course offerings sheet (.xlsx or .csv) into a scheduler configuration.

One row per course and programme: Entry Year, Level / Program, Semester, Course Code,
Course Title, L, T, P, C, No. of students, Course type, No. of groups for
tutorial/Practical. Faculty names come from a Faculty column, either on the same
sheet or on another sheet that lists them by course code.

Optional columns: Faculty, Tutorial faculty, Lab faculty, Lecture split, Lab rooms.
"""
import csv
import math
import re
from collections import Counter
from pathlib import Path

from scheduler import faculty_key, num


def _key(text):
    return re.sub(r'[^a-z0-9]', '', str(text or '').lower())


ALIASES = {
    'program': ('Level / Program', 'Level / Programme', 'Program', 'Programme'),
    'semester': ('Semester', 'Sem'),
    'code': ('Course Code',),
    'title': ('Course Title / Offering', 'Course Title', 'Course Name'),
    'L': ('L',), 'T': ('T',), 'P': ('P',),
    'students': ('No. of students', 'Number of students', 'Students', 'Enrolment', 'Enrollment'),
    'course_type': ('Course type', 'Offering type'),
    'groups': ('No. of groups for tutorial/Practical', 'No. of groups', 'Groups'),
    'faculty': ('Faculty', 'Faculty Name', 'Faculty Names', 'Instructor', 'Instructors',
                'Course Instructor', 'Instructor in charge', 'Course Coordinator', 'Faculty / Instructor'),
    'tutorial_faculty': ('Tutorial faculty',),
    'lab_faculty': ('Lab faculty', 'Practical faculty'),
    'lecture_split': ('Lecture split',),
    'lab_rooms': ('Lab rooms', 'Lab room'),
}
FIELDS = {_key(alias): field for field, names in ALIASES.items() for alias in names}
REQUIRED = {'program', 'semester', 'code', 'L', 'T', 'P', 'students'}
PROGRAMS = {
    'chemicalengineering': 'CHE', 'computerscienceandengineering': 'CSE',
    'electricalengineering': 'ELE', 'energyengineering': 'EEN',
    'energyscienceandengineering': 'EEN', 'energytransitionandsustainability': 'ETS',
    'ets': 'ETS',
}


def _sheets(path):
    """Yield (sheet name, rows of cell values). Merged cells repeat their value."""
    if Path(path).suffix.lower() == '.csv':
        with open(path, newline='', encoding='utf-8-sig') as handle:
            yield Path(path).stem, [list(row) for row in csv.reader(handle)]
        return
    try:
        import openpyxl
    except ImportError:
        raise ValueError('Reading Excel files needs openpyxl: python -m pip install openpyxl') from None
    book = openpyxl.load_workbook(path, data_only=True)
    for sheet in book.worksheets:
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        for area in sheet.merged_cells.ranges:
            value = sheet.cell(area.min_row, area.min_col).value
            for r in range(area.min_row - 1, min(area.max_row, len(rows))):
                for c in range(area.min_col - 1, min(area.max_col, len(rows[r]))):
                    rows[r][c] = value
        yield sheet.title, rows


def _table(rows, needed):
    """Find the header row holding `needed` fields; return the data rows as dicts."""
    for top, header in enumerate(rows[:20]):
        columns = {}
        for i, cell in enumerate(header):
            field = FIELDS.get(_key(cell))
            if field:
                columns.setdefault(field, i)
        if needed <= columns.keys():
            data = []
            for number, row in enumerate(rows[top + 1:], top + 2):
                record = {f: row[i] if i < len(row) else None for f, i in columns.items()}
                record = {f: '' if v is None else str(v).strip() for f, v in record.items()}
                if record['code']:
                    data.append(dict(record, row=number))
            return data
    return None


def _number(text, label, row, blank=0):
    text = text.strip().rstrip('.')
    if text in ('', '-', '–'):
        return blank
    try:
        value = float(text)
    except ValueError:
        value = -1
    if not 0 <= value < 10000:
        raise ValueError(f'Row {row}: "{text}" is not a valid number for {label}')
    return num(value)


def _people(text):
    """Split 'Prof. A; Prof. B' (also , / & and new lines) into names, ignoring placeholders."""
    text = re.sub(r'\bn\s*/\s*a\b', '', text, flags=re.I)
    return [name.strip() for name in re.split(r'[;,/&\n]|\band\b', text)
            if _key(faculty_key(name)) not in ('', 'tba', 'tbd', 'tbc', 'na', 'nil', 'none',
                                               'tobeannounced', 'tobedecided', 'tobeconfirmed')]


def _merge_people(old, new):
    seen = {faculty_key(n) for n in old}
    for name in new:
        if faculty_key(name) not in seen:
            old.append(name)
            seen.add(faculty_key(name))


def _programme(text, semester):
    """Return the semester cohort label and its full programme name."""
    match = re.match(r'\s*(b\.?\s*tech|m\.?\s*tech|ph\.?\s*d)\b\.?\s*(?:in\s+)?(.*)', text, re.I | re.S)
    level, subject = '', text
    if match:
        level = {'btech': 'B.Tech.', 'mtech': 'M.Tech.', 'phd': 'Ph.D.'}[_key(match[1])]
        subject = match[2] or text
    subject = ' '.join(subject.split()).strip(' -–—:')
    short = PROGRAMS.get(_key(subject), subject)
    prefix = '' if level in ('', 'B.Tech.') else _key(level).replace('tech', 'Tech').replace('phd', 'PhD') + ' '
    prefix = prefix[:1].upper() + prefix[1:]
    programme = f'{level} in {subject}' if level else subject
    return f'S{semester} {prefix}{short}', programme


def _lecture_blocks(hours, split, row):
    """Meeting lengths in hours. A split such as '2x80', '80+80' or '1.5+1.5' overrides the default."""
    if not split:
        if not hours:
            return []
        whole = int(hours)
        if hours == whole:
            return [1] * whole
        return [1] * (whole - 1) + [1.5] if whole else [1]
    blocks = []
    for part in re.split(r'[+,]', split):
        match = re.fullmatch(r'\s*(?:(\d+)\s*[x×*]\s*)?(\d+(?:\.\d+)?)\s*(?:min(?:ute)?s?|h(?:ou)?rs?|h)?\s*', part, re.I)
        if not match:
            raise ValueError(f'Row {row}: cannot read lecture split "{split}"')
        length = float(match[2])
        if length >= 30:  # class minutes: 50 -> 1 h, 80 -> 1.5 h, 110 -> 2 h
            length = round((length + 10) / 30) / 2
        if length < 1 or length * 2 % 1:
            raise ValueError(f'Row {row}: lecture split "{split}" has an unsupported length')
        blocks += [num(length)] * int(match[1] or 1)
    if sum(blocks) != hours:
        raise ValueError(f'Row {row}: lecture split "{split}" adds up to {num(sum(blocks))} h but L is {hours}')
    return blocks


def _practical_blocks(hours):
    """One block per week up to 4 hours; longer practicals are cut into blocks of 3 hours or less."""
    if not hours:
        return []
    hours = max(1, math.ceil(hours * 2) / 2)
    if hours <= 4:
        return [num(hours)]
    count = math.ceil(hours / 3)
    base = int(hours // count)
    blocks = [base] * count
    for i in range(int(hours) - base * count):
        blocks[i] += 1
    if hours % 1:
        blocks[-1] = num(blocks[-1] + hours % 1)
    return blocks


def read_offerings(path):
    """Return (offering rows, faculty by course code, notes) from the best matching sheet."""
    tables, faculty = [], {}
    for name, rows in _sheets(path):
        data = _table(rows, REQUIRED)
        if data:
            tables.append((name, data))
        listed = _table(rows, {'code', 'faculty'})
        for record in listed or []:
            _merge_people(faculty.setdefault(_key(record['code']), []), _people(record['faculty']))
    if not tables:
        raise ValueError('No sheet has the columns: Level / Program, Semester, Course Code, L, T, P, No. of students')
    # Prefer the sheet that names faculty, then the one with the most rows.
    name, data = max(tables, key=lambda t: (any(r.get('faculty') for r in t[1]), len(t[1])))
    notes = [f'Read {len(data)} rows from sheet "{name}".']
    others = [n for n, _ in tables if n != name]
    if others:
        notes.append('Other sheets with offering columns were not scheduled: ' + ', '.join(others))
    return data, faculty, notes


def build_config(path, base):
    """Build a configuration, keeping the rooms, days and hours of `base`. Returns (config, notes)."""
    data, listed_faculty, notes = read_offerings(path)
    types = base.get('room_types', {})
    offerings, sizes, cohorts_metadata, skipped = {}, Counter(), {}, []

    for record in data:
        row = record['row']
        code = ''.join(record['code'].split()).upper()
        students = int(_number(record['students'], 'No. of students', row))
        ltp = tuple(_number(record[k], k, row) for k in 'LTP')
        if not students or not any(ltp):
            skipped.append(f'{code} (row {row}: {"no students" if not students else "L, T and P are all zero"})')
            continue
        digits = re.fullmatch(r'(?:(?:semester|sem)\.?\s*)?(\d+)(?:\.0*)?', record['semester'], re.I)
        semester = int(digits[1]) if digits else 0
        if not semester or not record['program']:
            raise ValueError(f'Row {row}: Level / Program and Semester are required')
        cohort, programme = _programme(record['program'], semester)
        cohorts_metadata.setdefault(cohort, dict(semester=semester, programme=programme))
        offering = offerings.setdefault((code, ltp), dict(
            code=code, title='', ltp=ltp, cohorts=Counter(), faculty=[], tutorial_faculty=[],
            lab_faculty=[], groups=0, split='', lab_rooms=[], row=row, elective={}))
        offering['title'] = offering['title'] or ' '.join(record.get('title', '').split())
        offering['cohorts'][cohort] += students
        course_type = _key(record.get('course_type'))
        is_elective = course_type in {'elective', 'openelective', 'programelective',
                                      'programmeelective', 'departmentalelective', 'professionalelective'}
        offering['elective'][cohort] = offering['elective'].get(cohort, True) and is_elective
        offering['groups'] = max(offering['groups'], int(_number(record.get('groups', ''), 'No. of groups', row)))
        offering['split'] = offering['split'] or record.get('lecture_split', '')
        for field in ('faculty', 'tutorial_faculty', 'lab_faculty'):
            _merge_people(offering[field], _people(record.get(field, '')))
        for room in re.split(r'[;,\n]', record.get('lab_rooms', '')):
            if room.strip() and room.strip() not in offering['lab_rooms']:
                if room.strip() not in base['rooms']:
                    raise ValueError(f'Row {row}: unknown lab room "{room.strip()}"')
                offering['lab_rooms'].append(room.strip())

    if not offerings:
        raise ValueError('No rows with students and L-T-P hours were found')
    for offering in offerings.values():
        if not offering['faculty']:
            offering['faculty'] = list(listed_faculty.get(_key(offering['code']), []))
        for cohort, students in offering['cohorts'].items():
            sizes[cohort] = max(sizes[cohort], students)

    def largest_room(kind, allowed=()):
        return max((n for r, n in base['rooms'].items()
                    if types.get(r, 'classroom') == kind and (not allowed or r in allowed)), default=0)

    def group_count(offering, kind, allowed):
        if offering['groups']:
            return offering['groups']
        biggest = largest_room(kind, allowed)
        return math.ceil(sum(offering['cohorts'].values()) / biggest) if biggest else 1

    for offering in offerings.values():
        offering['tutorial_groups'] = group_count(offering, 'classroom', []) if offering['ltp'][1] else 0
        offering['lab_groups'] = group_count(offering, 'lab', offering['lab_rooms']) if offering['ltp'][2] else 0

    # Report every class that cannot fit a room at once, so the sheet can be fixed in one pass.
    problems = []
    for offering in offerings.values():
        total = sum(offering['cohorts'].values())
        for label, hours, count, kind, allowed in (
                ('lecture', offering['ltp'][0], 1, 'classroom', ()),
                ('tutorial', offering['ltp'][1], offering['tutorial_groups'], 'classroom', ()),
                ('lab', offering['ltp'][2], offering['lab_groups'], 'lab', offering['lab_rooms'])):
            if not hours:
                continue
            biggest, size = largest_room(kind, allowed), math.ceil(total / count)
            if not biggest:
                problems.append(f'{offering["code"]} needs a {kind} room for its {label}, and none is configured')
            elif size > biggest and label == 'lecture':
                problems.append(f'{offering["code"]} lecture has {total} students; the largest room holds {biggest}')
            elif size > biggest:
                problems.append(f'{offering["code"]} {label}: {count} group(s) of {size} students, but the largest '
                                f'room holds {biggest}. Set "No. of groups" to at least {math.ceil(total / biggest)} '
                                '(the total for the course across all programmes)')
    if problems:
        raise ValueError('\n'.join(problems))

    # Tutorial and lab groups are consecutive slices of each cohort's roll list, so a student
    # is in one group per course. Cutting a cohort at every boundary in use gives the smallest
    # sets of students that always move together.
    def cut(size, i, k):
        return (2 * i * size + k) // (2 * k)

    groups, slices = {}, {}
    for cohort, size in sizes.items():
        counts = {o[k] for o in offerings.values() if cohort in o['cohorts']
                  for k in ('tutorial_groups', 'lab_groups') if o[k] > 1}
        edges = sorted({0, size} | {cut(size, i, k) for k in counts for i in range(1, k)})
        if len(edges) > 2:
            plain = len(counts) == 1 and len(edges) - 1 == max(counts)
            slices[cohort] = {(f'G{i + 1}' if plain else f'roll {a + 1}-{b}'): (a, b)
                              for i, (a, b) in enumerate(zip(edges, edges[1:]))}
            groups[cohort] = {name: b - a for name, (a, b) in slices[cohort].items()}

    def audience(cohorts, i, count):
        """Cohorts and groups attending group i of `count`."""
        attending, selected = [], {}
        for cohort in cohorts:
            if cohort not in slices:
                attending.append(cohort)
                continue
            lo, hi = cut(sizes[cohort], i, count), cut(sizes[cohort], i + 1, count)
            names = [n for n, (a, b) in slices[cohort].items() if lo <= a and b <= hi]
            if names:
                attending.append(cohort)
                if len(names) < len(slices[cohort]):
                    selected[cohort] = names
        return (attending, selected) if attending else (list(cohorts), {})

    courses = []
    repeated = Counter(code for code, _ in offerings)
    for offering in offerings.values():
        code, cohorts = offering['code'], list(offering['cohorts'])
        total = sum(offering['cohorts'].values())
        base_name = f'{code} {offering["title"]}'.strip()
        if repeated[code] > 1:  # same code with different L-T-P is a separate course
            base_name += f' ({", ".join(cohorts)})'

        def add(label, blocks, faculty, students, branches=None, **extra):
            attending = branches or cohorts
            electives = [cohort for cohort in attending if offering['elective'][cohort]]
            if electives:
                extra['elective_cohorts'] = electives
            lengths = list(dict.fromkeys(blocks))
            for i, length in enumerate(lengths, 1):
                suffix = label if len(lengths) == 1 else f'{label} {i}'
                courses.append(dict(name=f'{base_name} [{suffix}]', branches=attending,
                                    hours=num(length * blocks.count(length)), duration=length,
                                    students=students, faculty=list(faculty), **extra))

        add('Lecture', _lecture_blocks(offering['ltp'][0], offering['split'], offering['row']),
            offering['faculty'], total, room_type='classroom')
        for kind, label, blocks, count, room_type in (
                ('tutorial', 'Tutorial', _lecture_blocks(offering['ltp'][1], '', offering['row']),
                 offering['tutorial_groups'], 'classroom'),
                ('lab', 'Lab', _practical_blocks(offering['ltp'][2]), offering['lab_groups'], 'lab')):
            for i in range(count):
                extra = dict(room_type=room_type)
                if count > 1:
                    extra['branches'], selected = audience(cohorts, i, count)
                    if selected:
                        extra['groups'] = selected
                if kind == 'lab' and offering['lab_rooms']:
                    extra['allowed_rooms'] = offering['lab_rooms']
                add(f'{label} G{i + 1}' if count > 1 else label, blocks,
                    offering[f'{kind}_faculty'] or offering['faculty'], math.ceil(total / count), **extra)

    if skipped:
        notes.append('Skipped: ' + '; '.join(skipped))
    missing = sorted({o['code'] for o in offerings.values() if not o['faculty']})
    if missing:
        notes.append(f'No faculty listed for {len(missing)} course(s), so faculty clashes are NOT checked for: '
                     + ', '.join(missing))
    config = {k: base[k] for k in ('rooms', 'days', 'hours', 'room_types', 'room_names') if k in base}
    long_names = {cohort: f'Semester {info["semester"]} · {info["programme"]}'
                  for cohort, info in cohorts_metadata.items()}
    config.update(branches=dict(sizes), branch_names=long_names, cohort_metadata=cohorts_metadata,
                  groups=groups, courses=courses)
    return config, notes
