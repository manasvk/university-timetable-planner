"""Turn a course offerings sheet (.xlsx or .csv) into a scheduler configuration.

One row per course and programme: Entry Year, Level / Program, Semester, Course Code,
Course Title, L, T, P, C, No. of students, Course type, No. of groups for
tutorial/Practical. Faculty names come from a Faculty column, either on the same
sheet or on another sheet that lists them by course code.

Optional columns: Faculty, Tutorial faculty, Lab faculty, Lecture split, Lab rooms,
Offering section, Lecture groups, Tutorial groups per programme, and Practical
groups per programme. The older combined group columns are also supported.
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
    'elective_group': ('Elective group',),
    'groups': ('No. of groups for tutorial/Practical', 'No. of groups', 'Groups'),
    'programme_groups': ('Groups per programme', 'Groups per program'),
    'lecture_groups': ('Lecture groups', 'No. of lecture groups'),
    'tutorial_groups': ('Tutorial groups per programme', 'Tutorial groups per program',
                        'Tutorial groups', 'No. of tutorial groups'),
    'lab_groups': ('Practical groups per programme', 'Practical groups per program',
                   'Practical groups', 'No. of practical groups', 'Lab groups'),
    'section': ('Offering section',),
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


def _group_number(record, field):
    value = _number(record.get(field, ''), ALIASES[field][0], record['row'])
    if value != int(value):
        raise ValueError(f'Row {record["row"]}: {ALIASES[field][0]} must be a whole number')
    return int(value)


def _lecture_blocks(hours, split, row):
    """Meeting lengths in hours. A split such as '2x80', '80+80' or '1.5+1.5' overrides the default."""
    if not split:
        if not hours:
            return []
        whole = int(hours)
        if hours == whole:
            return [1] * whole
        return [1] * (whole - 1) + [1.5] if whole else [.5]
    blocks = []
    for part in re.split(r'[+,]', split):
        match = re.fullmatch(r'\s*(?:(\d+)\s*[x×*]\s*)?(\d+(?:\.\d+)?)\s*(?:min(?:ute)?s?|h(?:ou)?rs?|h)?\s*', part, re.I)
        if not match:
            raise ValueError(f'Row {row}: cannot read lecture split "{split}"')
        length = float(match[2])
        if length >= 30:  # class minutes: 50 -> 1 h, 80 -> 1.5 h, 110 -> 2 h
            length = round((length + 10) / 30) / 2
        if length < .5 or length * 2 % 1:
            raise ValueError(f'Row {row}: lecture split "{split}" has an unsupported length')
        blocks += [num(length)] * int(match[1] or 1)
    if sum(blocks) != hours:
        raise ValueError(f'Row {row}: lecture split "{split}" adds up to {num(sum(blocks))} h but L is {hours}')
    return blocks


def _practical_blocks(hours):
    """One block per week up to four hours; split longer practicals into balanced blocks."""
    if not hours:
        return []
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


def _cut(size, i, count):
    return (2 * i * size + count) // (2 * count)


def _sections(offering, label, sizes, biggest):
    """Return groups for a component as (student count, cohort roll ranges)."""
    cohorts = offering['cohorts']
    total = sum(cohorts.values())
    if label == 'Lecture':
        count = offering['lecture_groups'] or 1
        if count > total:
            raise ValueError(f'{offering["code"]}: Lecture groups ({count}) exceeds enrolment ({total})')
        sections = []
        for i in range(count):
            start, end = _cut(total, i, count), _cut(total, i + 1, count)
            offset, ranges = 0, {}
            for cohort, size in cohorts.items():
                lo, hi = max(0, start - offset), min(size, end - offset)
                if lo < hi:
                    ranges[cohort] = (_cut(sizes[cohort], lo, size), _cut(sizes[cohort], hi, size))
                offset += size
            sections.append((end - start, ranges))
        return sections
    field = 'tutorial_groups' if label == 'Tutorial' else 'lab_groups'
    explicit = offering['component_groups'][field]
    per_programme = explicit or offering['programme_groups']
    if per_programme:
        if per_programme.keys() != cohorts.keys():
            raise ValueError(f'{offering["code"]}: enter {ALIASES[field][0]} for every cohort in the offering')
        return [(_cut(cohorts[b], i + 1, count) - _cut(cohorts[b], i, count),
                 {b: (_cut(sizes[b], i, count), _cut(sizes[b], i + 1, count))})
                for b, count in per_programme.items() for i in range(count)]
    count = offering['groups'] or (math.ceil(total / biggest) if biggest else 1)
    # Preserve the existing across-programme tutorial and lab split.
    return [(math.ceil(total / count), {b: (_cut(sizes[b], i, count), _cut(sizes[b], i + 1, count))
                                        for b in cohorts})
            for i in range(count)]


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
        if any(hours * 2 % 1 for hours in ltp):
            raise ValueError(f'Row {row}: L, T and P must be in half-hour increments')
        if not students or not any(ltp):
            skipped.append(f'{code} (row {row}: {"no students" if not students else "L, T and P are all zero"})')
            continue
        digits = re.fullmatch(r'(?:(?:semester|sem)\.?\s*)?(\d+)(?:\.0*)?', record['semester'], re.I)
        semester = int(digits[1]) if digits else 0
        if not semester or not record['program']:
            raise ValueError(f'Row {row}: Level / Program and Semester are required')
        cohort, programme = _programme(record['program'], semester)
        cohorts_metadata.setdefault(cohort, dict(semester=semester, programme=programme))
        section = record.get('section', '')
        offering = offerings.setdefault((code, ltp, section.casefold()), dict(
            code=code, title='', ltp=ltp, cohorts=Counter(), faculty=[], tutorial_faculty=[],
            lab_faculty=[], groups=0, programme_groups={}, section=section, split='', lab_rooms=[],
            lecture_groups=0, component_groups={'tutorial_groups': {}, 'lab_groups': {}},
            row=row, elective={}, elective_groups={}))
        offering['title'] = offering['title'] or ' '.join(record.get('title', '').split())
        offering['cohorts'][cohort] += students
        course_type = _key(record.get('course_type'))
        is_elective = course_type in {'elective', 'openelective', 'programelective',
                                      'programmeelective', 'departmentalelective', 'professionalelective'}
        offering['elective'][cohort] = offering['elective'].get(cohort, True) and is_elective
        elective_group = record.get('elective_group', '')
        if elective_group:
            if course_type and not is_elective:
                raise ValueError(f'Row {row}: a required course cannot have an Elective group')
            existing = offering['elective_groups'].setdefault(cohort, elective_group)
            if existing.casefold() != elective_group.casefold():
                raise ValueError(f'Row {row}: conflicting elective groups for {code} in {cohort}')
        offering['groups'] = max(offering['groups'], int(_number(record.get('groups', ''), 'No. of groups', row)))
        lecture_groups = _group_number(record, 'lecture_groups')
        if lecture_groups:
            if offering['lecture_groups'] not in (0, lecture_groups):
                raise ValueError(f'Row {row}: use the same Lecture groups count for all rows of {code}')
            offering['lecture_groups'] = lecture_groups
        for field, counts in [('programme_groups', offering['programme_groups']),
                              *offering['component_groups'].items()]:
            count = _group_number(record, field)
            if count and counts.setdefault(cohort, count) != count:
                raise ValueError(f'Row {row}: conflicting {ALIASES[field][0]} counts for {code} in {cohort}')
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
        programme_groups = offering['programme_groups']
        if programme_groups and (offering['groups'] or programme_groups.keys() != offering['cohorts'].keys()):
            raise ValueError(f'{offering["code"]}: enter Groups per programme for every cohort '
                             'in the offering and leave the total group column blank')
        if not offering['faculty']:
            offering['faculty'] = list(listed_faculty.get(_key(offering['code']), []))
        for cohort, students in offering['cohorts'].items():
            for field, counts in [('programme_groups', programme_groups), *offering['component_groups'].items()]:
                if counts.get(cohort, 0) > students:
                    raise ValueError(f'{offering["code"]} in {cohort}: {ALIASES[field][0]} exceeds enrolment ({students})')
            sizes[cohort] = max(sizes[cohort], students)

    def largest_room(kind, allowed=()):
        return max((n for r, n in base['rooms'].items()
                    if types.get(r, 'classroom') == kind and (not allowed or r in allowed)), default=0)

    # Plan all sections before creating student groups so every course can share
    # the same roll-list boundaries, even when its L, T and P counts differ.
    edges = {cohort: {0, size} for cohort, size in sizes.items()}
    problems = []
    for offering in offerings.values():
        lecture, tutorial, practical = offering['ltp']
        row = offering['row']
        code = offering['code']
        offering['components'] = []
        for label, blocks, room_type, allowed, faculty in (
                ('Lecture', _lecture_blocks(lecture, offering['split'], row), 'classroom', [], offering['faculty']),
                ('Tutorial', _lecture_blocks(tutorial, '', row), 'classroom', [],
                 offering['tutorial_faculty'] or offering['faculty']),
                ('Lab', _practical_blocks(practical), 'lab', offering['lab_rooms'],
                 offering['lab_faculty'] or offering['faculty'])):
            if not blocks:
                continue
            biggest = largest_room(room_type, allowed)
            if not biggest:
                problems.append(f'{code} needs a {room_type} room for its {label.lower()}, and none is configured')
                continue
            sections = _sections(offering, label, sizes, biggest)
            largest_group = max(students for students, _ in sections)
            if largest_group > biggest:
                column = {'Lecture': 'Lecture groups', 'Tutorial': 'Tutorial groups per programme',
                          'Lab': 'Practical groups per programme'}[label]
                if label != 'Lecture' and not (offering['programme_groups'] or any(offering['component_groups'].values())):
                    capacity_groups = math.ceil(sum(offering['cohorts'].values()) / biggest)
                    column = f'No. of groups to at least {capacity_groups}'
                problems.append(f'{code} {label.lower()}: {len(sections)} group(s), up to {largest_group} students each, '
                                f'but the largest room holds {biggest}. Increase {column}.')
                continue
            for _, ranges in sections:
                for cohort, (lo, hi) in ranges.items():
                    edges[cohort].update((lo, hi))
            offering['components'].append((label, blocks, room_type, allowed, faculty, sections))
    if problems:
        raise ValueError('\n'.join(problems))

    groups, slices = {}, {}
    for cohort, boundaries in edges.items():
        boundaries = sorted(boundaries)
        count = len(boundaries) - 1
        if count == 1:
            continue
        plain = boundaries == [_cut(sizes[cohort], i, count) for i in range(count + 1)]
        slices[cohort] = {(f'G{i + 1}' if plain else f'roll {a + 1}-{b}'): (a, b)
                          for i, (a, b) in enumerate(zip(boundaries, boundaries[1:]))}
        groups[cohort] = {name: b - a for name, (a, b) in slices[cohort].items()}

    courses = []
    repeated = Counter(o['code'] for o in offerings.values())
    for offering in offerings.values():
        code, cohorts = offering['code'], list(offering['cohorts'])
        base_name = f'{code} {offering["title"]}'.strip()
        if repeated[code] > 1:
            description = ', '.join(filter(None, [', '.join(cohorts), offering['section']]))
            base_name += f' ({description})'

        def add(label, blocks, faculty, students, branches=None, **extra):
            attending = branches or cohorts
            electives = [cohort for cohort in attending if offering['elective'][cohort]]
            if electives:
                extra['elective_cohorts'] = electives
            choices = {cohort: offering['elective_groups'][cohort]
                       for cohort in attending if cohort in offering['elective_groups']}
            if choices:
                extra['elective_groups'] = choices
            lengths = list(dict.fromkeys(blocks))
            for i, length in enumerate(lengths, 1):
                suffix = label if len(lengths) == 1 else f'{label} {i}'
                courses.append(dict(name=f'{base_name} [{suffix}]', branches=attending,
                                    hours=num(length * blocks.count(length)), duration=length,
                                    students=students, faculty=list(faculty), **extra))

        for label, blocks, room_type, allowed, faculty, sections in offering['components']:
            field = 'tutorial_groups' if label == 'Tutorial' else 'lab_groups'
            per_programme = label != 'Lecture' and (offering['component_groups'][field] or offering['programme_groups'])
            section_numbers = Counter()
            for i, (students, ranges) in enumerate(sections, 1):
                attending, selected = [], {}
                for cohort, (lo, hi) in ranges.items():
                    if lo == hi:
                        continue
                    attending.append(cohort)
                    if (lo, hi) != (0, sizes[cohort]):
                        selected[cohort] = [name for name, (a, b) in slices[cohort].items() if lo <= a and b <= hi]
                if not attending:
                    raise ValueError(f'{code} {label.lower()}: group {i} is empty; reduce No. of groups')
                name = label
                if per_programme:
                    cohort = attending[0]
                    section_numbers[cohort] += 1
                    name = f'{label} {cohort} G{section_numbers[cohort]}'
                elif len(sections) > 1:
                    name = f'{label} G{i}'
                extra = dict(room_type=room_type)
                if selected or per_programme:
                    extra['groups'] = selected
                if allowed:
                    extra['allowed_rooms'] = allowed
                add(name, blocks, faculty, students, attending, **extra)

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
