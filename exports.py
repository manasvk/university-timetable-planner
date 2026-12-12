"""Excel and CSV outputs: room-wise schedule for staff, cohort timetables, faculty schedules."""
import csv
import datetime as dt
import re
from pathlib import Path

from calendar_schedule import WEEKDAYS, monday
from scheduler import DAYS, clock, display_hours, faculty_key, faculty_names, num, slots_for, teaching_time

UNASSIGNED = '(not assigned)'
LIST_HEADER = ['Day', 'Start', 'End', 'Course code', 'Course title', 'Type', 'Group', 'Room',
               'Programmes', 'Students']
KIND_FILL = {'Tutorial': 'FCE4D6', 'Lab': 'DDEBF7'}


def class_end(start, duration):
    """Classes finish 10 minutes early: 1 h is 08:00-08:50, 1.5 h is 08:00-09:20."""
    return start + duration - 1 / 6


def describe(name):
    """Split 'CODE Title [Tutorial G1]' into (code, title, kind, group)."""
    tag = re.search(r'\s*\[([^\]]*)\]\s*$', name)
    rest = name[:tag.start()] if tag else name
    kind, _, group = (tag[1] if tag else 'Lecture').partition(' ')
    if kind == 'Lecture':
        group = ''
    match = re.match(r'([A-Z]{3,5}\d{3,4}[A-Z]?)\s*(.*)$', rest)
    code, title = (match[1], match[2]) if match else (rest, '')
    return code, title, kind, group


def sessions(config, schedule):
    """One record per placed meeting, ordered by day, time and room."""
    courses = {c['name']: c for c in config['courses']}
    teachers, long_names = faculty_names(config), config.get('branch_names', {})
    days = config.get('days', DAYS)
    out = []
    for a in schedule:
        course = courses[a['course']]
        code, title, kind, group = describe(a['course'])
        selected = course.get('groups', {})
        everyone = config.get('groups', {})
        cohorts = [(long_names.get(b, b), ', '.join(selected.get(b, [])), b) for b in course['branches']]
        students = course.get('students') or sum(
            sum(everyone[b][g] for g in selected.get(b, everyone[b])) if b in everyone else config['branches'][b]
            for b in course['branches'])
        out.append(dict(
            course=a['course'], code=code, title=title, kind=kind, group=group, day=a['day'],
            date=a.get('date'), one_off=a.get('one_off', False),
            start=a['hour'], duration=course.get('duration', 1), room=a['room'], cohorts=cohorts,
            faculty=[teachers[k] for k in dict.fromkeys(map(faculty_key, course.get('faculty', []))) if k],
            students=students))
    return sorted(out, key=lambda s: (days.index(s['day']), s['start'], s['room'], s['course']))


def _row(s):
    day = f'{s["day"]} {s["date"]}' if s['date'] else s['day']
    return [day, clock(s['start']), clock(class_end(s['start'], s['duration'])), s['code'],
            s['title'], 'One-off' if s['one_off'] else s['kind'], s['group'], s['room'],
            '; '.join(f'{b} ({g})' if g and s['kind'] == 'Lecture' else b for b, g, _ in s['cohorts']),
            s['students']]


def _unique(name, used, limit):
    base = name[:limit].strip() or 'Sheet'
    candidate, n = base, 2
    while candidate.lower() in used:
        candidate = f'{base[:limit - len(str(n)) - 1]} {n}'
        n += 1
    used.add(candidate.lower())
    return candidate


def _sheet(book, name, used):
    return book.create_sheet(_unique(re.sub(r'[\[\]:*?/\\\']', '-', name), used, 31))


def _styles():
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        raise ValueError('Excel export needs openpyxl: python -m pip install openpyxl') from None

    def put(sheet, row, column, value, fill=None, bold=False, colour='000000', size=11,
            font='Calibri', align='center'):
        cell = sheet.cell(row, column, value)
        if isinstance(value, str):
            cell.data_type = 's'  # text from input files is never a formula
        cell.font = Font(name=font, size=size, bold=bold, color=colour)
        cell.alignment = Alignment(horizontal=align, vertical='center', wrap_text=True)
        if fill:
            cell.fill = PatternFill('solid', fgColor=fill)
        return cell

    def new_book():
        book = openpyxl.Workbook()
        book.remove(book.active)
        return book

    def widths(sheet, values):
        for i, width in enumerate(values, 1):
            sheet.column_dimensions[get_column_letter(i)].width = width

    def title(sheet, text, columns):
        put(sheet, 1, 1, text, fill='8A1538', bold=True, colour='FFFFFF', size=14, font='Cambria')
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columns)

    def header(sheet, row, values):
        for i, value in enumerate(values, 1):
            put(sheet, row, i, value, fill='172B4D', bold=True, colour='FFFFFF', size=9, font='Cambria')

    return new_book, put, widths, title, header


def _check_dates(start_date, end_date):
    if bool(start_date) != bool(end_date):
        raise ValueError('Give both a start date and an end date, or neither')
    if start_date and not 0 <= (end_date - start_date).days <= 370:
        raise ValueError('The end date must be within a year after the start date')


def room_workbook(config, schedule, path, start_date=None, end_date=None, *, one_offs=(), cleared_weeks=()):
    """Staff view laid out like the schedule of classes: a sheet per room, half-hour columns.

    With start and end dates there is a row per calendar date; without them, one typical week.
    """
    new_book, put, widths, title, header = _styles()
    _check_dates(start_date, end_date)
    meetings = sessions(config, schedule)
    days = config.get('days', DAYS)
    # Configured days may be written as 'Mon' or 'Monday'.
    configured = {d[:3].lower(): d for d in days}
    if start_date:
        for event in one_offs:
            stamp = dt.date.fromisoformat(event['date'])
            if start_date <= stamp <= end_date:
                day = configured[WEEKDAYS[stamp.weekday()][:3].lower()]
                course = event['course']
                extra_config = dict(config, courses=[course])
                extra = dict(course=course['name'], day=day, hour=event['hour'], room=event['room'],
                             date=event['date'], one_off=True)
                meetings.extend(sessions(extra_config, [extra]))
    first = min([8.0] + [s['start'] for s in meetings])
    last = max([20.5] + [s['start'] + s['duration'] for s in meetings])
    columns = [first + i / 2 for i in range(int(round((last - first) * 2)))]
    if start_date:
        calendar = [start_date + dt.timedelta(i) for i in range((end_date - start_date).days + 1)]
        week = [(date, WEEKDAYS[date.weekday()]) for date in calendar]
    else:
        week = [(None, day) for day in days]
    book, used = new_book(), set()
    names = config.get('room_names', {})
    for room in config['rooms']:
        label = names.get(room)
        sheet = _sheet(book, f'{room}-{label}' if label else room, used)
        title(sheet, f'{room} | {label}' if label else room, len(columns) + 2)
        header(sheet, 2, ['Date', 'Day'] + [f'{clock(t)}-{clock(t + .5)}' for t in columns])
        sheet.row_dimensions[2].height = 33.75
        widths(sheet, [14, 14.86] + [18] * len(columns))
        in_room = [s for s in meetings if s['room'] == room]
        for r, (date, day) in enumerate(week, 3):
            band = 'F8F3EC' if r % 2 else 'FFFFFF'
            cell = put(sheet, r, 1, date, fill=band)
            if date:
                cell.number_format = 'dd mmm yyyy'
            put(sheet, r, 2, day, fill=band)
            cleared = date is not None and monday(date) in cleared_weeks
            stamp = date.isoformat() if date else None
            today = [s for s in in_room if s['day'] == configured.get(day[:3].lower())
                     and (s['date'] == stamp if s['date'] else not cleared)]
            lines = 0
            for c, t in enumerate(columns, 3):
                here = [s for s in today
                        if s['start'] < t + .5 and class_end(s['start'], s['duration']) > t]
                blocks = []
                for s in here:
                    what = ('One-off' if s['one_off'] else
                            f'{s["kind"]} {s["group"]}'.strip() if s['kind'] != 'Lecture' else '')
                    blocks.append('\n'.join([
                        f'{s["code"]} {s["title"]}'.strip(), '; '.join(s['faculty']) or UNASSIGNED,
                        f'{clock(s["start"])}-{clock(class_end(s["start"], s["duration"]))}']
                        + [f'{long_name} | {what or group or "All groups"}' for long_name, group, _ in s['cohorts']]))
                fill = KIND_FILL.get(here[0]['kind'], 'E2F0D9') if here else band
                text = '\n---\n'.join(blocks)
                put(sheet, r, c, text or None, fill=fill)
                # About 18 characters of 11 pt text fit on one line of an 18-wide column.
                lines = max(lines, sum(len(line) // 18 + 1 for line in text.split('\n')))
            # Grow the row so that no booking is cut off (409 pt is Excel's limit).
            sheet.row_dimensions[r].height = min(409, max(69.75, 15 * lines))
        sheet.freeze_panes = 'C3'
    book.save(path)


def timetable_workbook(config, schedule, path):
    """The planner's weekly grid (time by day), one sheet per cohort."""
    new_book, put, widths, title, header = _styles()
    meetings = sessions(config, schedule)
    days = config.get('days', DAYS)
    calendar = config.get('calendar_days')
    if calendar is not None:
        days = [day for day in days if day in calendar]
    times = display_hours(config)
    open_time = teaching_time(config)
    book, used = new_book(), set()
    for cohort in config['branches']:
        sheet = _sheet(book, cohort, used)
        title(sheet, config.get('branch_names', {}).get(cohort, cohort), len(days) + 1)
        header(sheet, 2, ['Time'] + [f'{day} {calendar[day]}' if calendar else day for day in days])
        widths(sheet, [14] + [34] * len(days))
        mine = [s for s in meetings if any(b == cohort for _, _, b in s['cohorts'])]
        for r, t in enumerate(times, 3):
            put(sheet, r, 1, f'{clock(t)}-{clock(t + .5)}', fill='E8EEF5')
            tallest = 1
            for c, day in enumerate(days, 2):
                if 12 <= t < 14:
                    put(sheet, r, c, 'LUNCH', fill='EDF0F4')
                    continue
                if (day, t) not in open_time:
                    put(sheet, r, c, 'CLOSED', fill='EDF0F4')
                    continue
                here = [s for s in mine if s['day'] == day and s['start'] <= t < s['start'] + s['duration']]
                text = '\n'.join(
                    f'{s["code"]} {"One-off" if s["one_off"] else s["kind"]} {s["group"]}'.strip() + f' | {s["room"]}'
                    + (f' | {"; ".join(s["faculty"])}' if s['faculty'] else '') for s in here)
                put(sheet, r, c, text or None,
                    fill=KIND_FILL.get(here[0]['kind'], 'E2F0D9') if here else 'FFFFFF')
                tallest = max(tallest, len(here))
            sheet.row_dimensions[r].height = max(30, 30 * tallest)
        sheet.freeze_panes = 'B3'
        sheet.page_setup.orientation = 'landscape'
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToHeight = 0
    book.save(path)


def by_faculty(config, schedule):
    """{faculty name: sessions}. Co-taught sessions appear under each person."""
    meetings = sessions(config, schedule)
    out = {name: [] for name in sorted(faculty_names(config).values(), key=faculty_key)}
    for s in meetings:
        for name in s['faculty'] or [UNASSIGNED]:
            out.setdefault(name, []).append(s)
    return out


def faculty_workbook(config, schedule, path):
    """A combined filterable list, then one sheet per faculty member."""
    new_book, put, widths, title, header = _styles()
    people = by_faculty(config, schedule)
    sizes = [12, 8, 8, 14, 44, 10, 8, 14, 60, 10]
    book, used = new_book(), set()

    def rows(sheet, top, values):
        for r, record in enumerate(values, top):
            for c, value in enumerate(record, 1):
                put(sheet, r, c, value, align='left')

    overview = _sheet(book, 'All faculty', used)
    header(overview, 1, ['Faculty'] + LIST_HEADER)
    widths(overview, [30] + sizes)
    rows(overview, 2, [[name] + _row(s) for name, mine in people.items() for s in mine])
    overview.freeze_panes = 'B2'
    overview.auto_filter.ref = overview.dimensions
    for name, mine in people.items():
        sheet = _sheet(book, name, used)
        hours = num(sum(s['duration'] for s in mine))
        courses = len({s['code'] for s in mine})
        period = 'in selected week' if 'calendar_days' in config else 'per week'
        title(sheet, f'{name} | {courses} course(s), {hours} timetabled hour(s) {period}', len(LIST_HEADER))
        header(sheet, 2, LIST_HEADER)
        widths(sheet, sizes)
        rows(sheet, 3, [_row(s) for s in mine])
        sheet.freeze_panes = 'A3'
    book.save(path)


def faculty_csvs(config, schedule, folder):
    """One CSV per faculty member. Returns the paths written."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    used, paths = set(), []

    def safe(value):  # stop spreadsheet programs reading input text as a formula
        return "'" + value if isinstance(value, str) and value[:1] in ('=', '+', '-', '@') else value

    for name, mine in by_faculty(config, schedule).items():
        if name == UNASSIGNED:
            continue
        stem = ' '.join(re.sub(r'[^\w .-]', ' ', name).split()).strip('. ')
        path = folder / (_unique(stem or 'faculty', used, 80) + '.csv')
        with path.open('w', newline='', encoding='utf-8-sig') as handle:
            writer = csv.writer(handle)
            writer.writerow(LIST_HEADER)
            writer.writerows([safe(v) for v in _row(s)] for s in mine)
        paths.append(path)
    return paths


def export_all(config, schedule, folder, start_date=None, end_date=None, *, one_offs=(),
               cleared_weeks=(), week_view=None):
    """Write every output into a new time-stamped folder inside `folder` and return it."""
    _styles(), _check_dates(start_date, end_date)  # fail before creating anything
    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S')
    target, n = Path(folder) / f'timetable_export_{stamp}', 2
    while target.exists():
        target, n = Path(folder) / f'timetable_export_{stamp}_{n}', n + 1
    target.mkdir(parents=True)
    room_workbook(config, schedule, target / 'room_schedule_staff.xlsx', start_date, end_date,
                  one_offs=one_offs, cleared_weeks=cleared_weeks)
    display_config, displayed = week_view if week_view is not None else (config, schedule)
    timetable_workbook(display_config, displayed, target / 'timetable_by_cohort.xlsx')
    faculty_workbook(display_config, displayed, target / 'faculty_schedule.xlsx')
    faculty_csvs(display_config, displayed, target / 'faculty_csv')
    return target
