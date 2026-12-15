import csv
import datetime as dt
import importlib.util
import tempfile
import unittest
from pathlib import Path

from calendar_schedule import check_one_offs, week_schedule
from editing import ScheduleEditor
from exports import export_all
from offerings import build_config
from scheduler import prepare, solve, validate

HAS_EXCEL = importlib.util.find_spec('openpyxl') is not None
HEADER = ['Entry Year', 'Level / Program', 'Semester', 'Course Code', 'Course Title / Offering',
          'L', 'T', 'P', 'C', 'No. of students', 'Course type', 'No.of groups for tutorial/Practical']
CHE, EEN = 'B.Tech. in Chemical Engineering', 'B.Tech. in Energy Engineering'
BASE = {'rooms': {'R1': 80, 'R2': 80, 'LAB': 40}, 'room_types': {'LAB': 'lab'},
        'days': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'], 'hours': [8, 9, 10, 11, 14, 15, 16]}


def write_csv(folder, rows, extra=()):
    path = Path(folder) / 'offerings.csv'
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER + list(extra))
        writer.writerows(rows)
    return path


def row(program, semester, code, ltp, students, groups='', *extra):
    return ['2026-27', program, semester, code, 'Example ' + code, *ltp, 4, students, '', groups, *extra]


class FacultyTests(unittest.TestCase):
    def setUp(self):
        self.c = {'branches': {'Y1': 30, 'Y3': 30}, 'rooms': {'A': 40, 'B': 40},
                  'days': ['Monday'], 'hours': [9, 10], 'courses': [
                      {'name': 'First', 'branches': ['Y1'], 'hours': 1, 'faculty': ['Prof. A. Rao']},
                      {'name': 'Third', 'branches': ['Y3'], 'hours': 1, 'faculty': ['a rao', 'Dr. B']}]}

    def test_one_person_across_years_is_never_double_booked(self):
        result = solve(self.c, attempts=3, seconds=2)
        self.assertEqual(len({a['hour'] for a in result['schedule']}), 2)
        clash = [dict(course=c, day='Monday', hour=9, room=r) for c, r in (('First', 'A'), ('Third', 'B'))]
        self.assertTrue(any(e.startswith('Faculty collision: Prof. A. Rao') for e in validate(self.c, clash)))
        editor = ScheduleEditor(self.c)
        editor.place('First', 'Monday', 9, 'A')
        with self.assertRaisesRegex(ValueError, 'Prof. A. Rao is already teaching First'):
            editor.place('Third', 'Monday', 9, 'B')

    def test_faculty_overload_is_reported(self):
        for course in self.c['courses']:
            course['hours'] = 2
        with self.assertRaisesRegex(ValueError, 'Too many hours for Prof. A. Rao'):
            prepare(self.c)

    def test_eighty_minute_sessions(self):
        c = {'branches': {'Y1': 30}, 'rooms': {'A': 40}, 'days': ['Monday'], 'hours': [10, 11, 14],
             'courses': [{'name': 'Long', 'branches': ['Y1'], 'hours': 1.5, 'duration': 1.5},
                         {'name': 'Short', 'branches': ['Y1'], 'hours': 1}]}
        editor = ScheduleEditor(c)
        with self.assertRaisesRegex(ValueError, 'lunch'):
            editor.place('Long', 'Monday', 11, 'A')
        editor.place('Long', 'Monday', 10, 'A')
        with self.assertRaisesRegex(ValueError, 'start on the hour'):
            editor.place('Short', 'Monday', 11.5, 'A')
        with self.assertRaisesRegex(ValueError, 'Long'):
            editor.place('Short', 'Monday', 11, 'A')
        editor.place('Short', 'Monday', 14, 'A')
        self.assertEqual(validate(c, editor.schedule), [])

    def test_electives_cannot_override_another_cohorts_conflict(self):
        first, second = self.c['courses']
        for course in (first, second):
            course.update(branches=['Y1', 'Y3'], elective_cohorts=['Y1'], faculty=[])
        editor = ScheduleEditor(dict(self.c, rooms={'A': 80, 'B': 80}))
        editor.place('First', 'Monday', 9, 'A')
        with self.assertRaisesRegex(ValueError, 'Student conflict for .*Y3.*First in A'):
            editor.place('Third', 'Monday', 9, 'B')
        for course in (first, second):
            course['elective_cohorts'].append('Y3')
        config = dict(editor.config, hours=[9])
        result = solve(config)
        self.assertEqual(result['status'], 'valid')
        self.assertEqual({a['hour'] for a in result['schedule']}, {9})
        editor = ScheduleEditor(config)
        editor.place('First', 'Monday', 9, 'A')
        editor.place('Third', 'Monday', 9, 'B')
        self.assertEqual(validate(config, editor.schedule), [])

    def test_parallel_electives_still_obey_room_faculty_and_student_constraints(self):
        self.c['rooms']['Small'] = 20
        first, second = self.c['courses']
        for course in (first, second):
            course.update(branches=['Y1'], elective_cohorts=['Y1'], faculty=[])
        editor = ScheduleEditor(self.c)
        editor.place('First', 'Monday', 9, 'A')
        with self.assertRaisesRegex(ValueError, 'Occupied by First in A'):
            editor.place('Third', 'Monday', 9, 'A')
        with self.assertRaisesRegex(ValueError, '20 seats for 30 students'):
            editor.place('Third', 'Monday', 9, 'Small')
        editor.place('Third', 'Monday', 9, 'B')
        self.assertEqual(validate(self.c, editor.schedule), [])

        for course in (first, second):
            course['student_ids'] = ['shared-student']
            course['faculty'] = ['Prof. A. Rao']
        editor = ScheduleEditor(self.c)
        editor.place('First', 'Monday', 9, 'A')
        conflicts, _ = editor.availability('Third', 'Monday', 9, detailed=True)
        self.assertTrue(any('Shared enrolled students: First' in reason for reason in conflicts))
        self.assertTrue(any('Prof. A. Rao is already teaching First' in reason for reason in conflicts))

    def test_elective_lecture_and_its_tutorial_cannot_overlap(self):
        first, second = self.c['courses']
        for course in (first, second):
            course.update(branches=['Y1'], elective_cohorts=['Y1'], faculty=[])
        first['name'] = 'Elective [Lecture]'
        second['name'] = 'Elective [Tutorial]'
        _, graph, _ = prepare(self.c)
        self.assertIn(second['name'], graph[first['name']])

    def test_named_elective_groups_apply_to_each_cohort_in_shared_classes(self):
        def course(name, cohorts, elective_groups):
            return dict(name=name, branches=cohorts, elective_groups=elective_groups, hours=1)

        config = dict(self.c, branches={'CSE': 20, 'Energy': 20}, courses=[
            course('Thermodynamics [Lecture]', ['CSE', 'Energy'], {'CSE': 'Engineering'}),
            course('Materials [Lecture]', ['CSE', 'Energy'], {'CSE': 'Engineering'}),
            course('Electrical [Lecture]', ['CSE'], {'CSE': 'engineering'}),
            course('Psychology [Lecture]', ['CSE', 'Energy'], {'CSE': 'Humanities', 'Energy': 'Humanities'}),
            course('Environment [Lecture]', ['CSE', 'Energy'], {'CSE': 'Humanities', 'Energy': 'Humanities'}),
        ], hours=[9, 10, 11])
        _, graph, _ = prepare(config)
        self.assertIn('Materials [Lecture]', graph['Thermodynamics [Lecture]'])
        self.assertNotIn('Electrical [Lecture]', graph['Thermodynamics [Lecture]'])
        self.assertIn('Psychology [Lecture]', graph['Electrical [Lecture]'])
        self.assertNotIn('Environment [Lecture]', graph['Psychology [Lecture]'])
        editor = ScheduleEditor(config)
        editor.place('Thermodynamics [Lecture]', 'Monday', 9, 'A')
        editor.place('Electrical [Lecture]', 'Monday', 9, 'B')
        with self.assertRaisesRegex(ValueError, 'Student conflict for .*Energy'):
            editor.place('Materials [Lecture]', 'Monday', 9, 'B')
        result = solve(config, attempts=1)
        self.assertEqual(result['status'], 'valid')
        self.assertEqual(validate(config, result['schedule']), [])

    def test_distinct_choice_groups_each_need_teaching_time(self):
        self.c['courses'][0].update(elective_groups={'Y1': 'Engineering'}, faculty=[])
        self.c['courses'][1].update(branches=['Y1'], elective_groups={'Y1': 'Humanities'}, faculty=[])
        with self.assertRaisesRegex(ValueError, 'Too many hours'):
            prepare(dict(self.c, hours=[9]))


class ImportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def test_shared_course_from_two_programmes(self):
        path = write_csv(self.folder, [row(CHE, 2, 'ABCL1001', ('3.', '1.', '0.'), 19),
                                       row(EEN, 4, 'ABCL1001', ('3.', '1.', '0.'), 2)])
        config, notes = build_config(path, BASE)
        self.assertEqual(config['branches'], {'S2 CHE': 19, 'S4 EEN': 2})
        self.assertEqual(config['cohort_metadata']['S4 EEN'],
                         {'semester': 4, 'programme': EEN})
        self.assertEqual([(c['name'], c['hours'], c['students']) for c in config['courses']],
                         [('ABCL1001 Example ABCL1001 [Lecture]', 3, 21),
                          ('ABCL1001 Example ABCL1001 [Tutorial]', 1, 21)])
        self.assertTrue(any('No faculty listed' in n for n in notes))
        prepare(config)

    def test_shared_lecture_keeps_each_programmes_two_sections(self):
        rows = [row(programme, 1, 'ABCL1001', (1, 1, 2), 40, '', 2, 'First intake')
                for programme in (CHE, EEN)]
        rows.append(row(CHE, 3, 'ABCL1001', (1, 1, 2), 40, '', 2, 'Second intake'))
        path = write_csv(self.folder, rows, extra=['Groups per programme', 'Offering section'])
        config, _ = build_config(path, BASE)
        self.assertEqual(config['groups'], {cohort: {'G1': 20, 'G2': 20}
                                            for cohort in ('S1 CHE', 'S1 EEN', 'S3 CHE')})
        lectures = [course for course in config['courses'] if course['name'].endswith('[Lecture]')]
        self.assertEqual([(course['branches'], course['students']) for course in lectures],
                         [(['S1 CHE', 'S1 EEN'], 80), (['S3 CHE'], 40)])
        for label in ('Tutorial', 'Lab'):
            sections = [course for course in config['courses'] if f'[{label} ' in course['name']]
            self.assertEqual(len(sections), 6)
            self.assertEqual({(branch, tuple(course['groups'][branch]), course['students'])
                              for course in sections for branch in course['branches']},
                             {(cohort, (group,), 20)
                              for cohort in config['groups'] for group in ('G1', 'G2')})
            self.assertTrue(all(len(course['branches']) == 1 for course in sections))
        prepare(config)

    def test_each_component_has_its_own_groups_and_weekly_hours(self):
        path = write_csv(self.folder, [row(CHE, 1, 'ABCL1001', (3, 1, 2), 60, '', 2, 3, 4)],
                         extra=['Lecture groups', 'Tutorial groups per programme', 'Practical groups per programme'])
        config, _ = build_config(path, BASE)
        courses, graph, _ = prepare(config)
        for label, count, hours, room_type in [('Lecture', 2, 3, 'classroom'),
                                                ('Tutorial', 3, 1, 'classroom'), ('Lab', 4, 2, 'lab')]:
            sections = [c for name, c in courses.items() if f'[{label} ' in name]
            self.assertEqual(len(sections), count)
            self.assertTrue(all(c['hours'] == hours and c['room_type'] == room_type for c in sections))
            self.assertEqual(sum(c['students'] for c in sections), 60)
            for group in config['groups']['S1 CHE']:
                self.assertEqual(sum(('S1 CHE', group) in c['audience'] for c in sections), 1)
        lecture = next(name for name in courses if '[Lecture G1]' in name)
        tutorial = next(name for name in courses if '[Tutorial S1 CHE G2]' in name)
        self.assertIn(tutorial, graph[lecture])
        result = solve(config, attempts=1)
        self.assertEqual(result['status'], 'valid')
        self.assertEqual(len(result['schedule']), 13)
        self.assertEqual(validate(config, result['schedule']), [])

    def test_shared_lecture_groups_fit_rooms_and_can_span_cohorts(self):
        path = write_csv(self.folder, [
            row(CHE, 1, 'ABCL1001', (1, 0, 0), 55, '', 2),
            row(EEN, 3, 'ABCL1001', (1, 0, 0), 35, '', ''),
        ], extra=['Lecture groups'])
        config, _ = build_config(path, dict(BASE, rooms={'R1': 50}))
        self.assertEqual([course['students'] for course in config['courses']], [45, 45])
        self.assertEqual(config['courses'][1]['branches'], ['S1 CHE', 'S3 EEN'])
        prepare(config)

    def test_half_hour_values_are_scheduled_without_rounding(self):
        path = write_csv(self.folder, [row(CHE, 1, 'ABCL1001', (.5, 0, .5), 20)])
        config, _ = build_config(path, BASE)
        self.assertEqual([(course['hours'], course['duration']) for course in config['courses']],
                         [(.5, .5), (.5, .5)])
        result = solve(config, attempts=1)
        self.assertEqual(result['status'], 'valid')
        self.assertEqual(validate(config, result['schedule']), [])

    def test_same_programme_in_consecutive_semesters_remains_two_cohorts(self):
        source = write_csv(self.folder, [row(CHE, 3, 'ACHL1001', (1, 0, 0), 19),
                                         row(CHE, 4, 'ACHL1001', (1, 0, 0), 2)])
        config, _ = build_config(source, BASE)
        self.assertEqual(config['branches'], {'S3 CHE': 19, 'S4 CHE': 2})
        self.assertEqual(len(config['courses']), 1)
        self.assertEqual(set(config['courses'][0]['branches']), {'S3 CHE', 'S4 CHE'})
        self.assertEqual(config['courses'][0]['students'], 21)
        result = solve(config)
        self.assertEqual(result['status'], 'valid')
        self.assertEqual(len(result['schedule']), 1)
        self.assertEqual(validate(config, result['schedule']), [])

    def test_elective_status_is_preserved_for_each_cohort(self):
        chem = row(CHE, 2, 'ACHL1001', ('3.', '1.', '0.'), 19)
        chem[10] = 'Elective'
        energy = row(EEN, 4, 'ACHL1001', ('3.', '1.', '0.'), 2)
        config, _ = build_config(write_csv(self.folder, [chem, energy]), BASE)
        for course in config['courses']:
            self.assertEqual(course['students'], 21)
            self.assertEqual(course['elective_cohorts'], ['S2 CHE'])
            self.assertEqual(set(course['branches']), {'S2 CHE', 'S4 EEN'})

    def test_imported_elective_group_stays_with_its_programme(self):
        rows = [row(CHE, 3, 'ABCL1001', (1, 1, 0), 20, '', 'Engineering'),
                row(EEN, 3, 'ABCL1001', (1, 1, 0), 20, '', '')]
        path = write_csv(self.folder, rows, extra=['Elective group'])
        config, _ = build_config(path, BASE)
        self.assertEqual(len(config['courses']), 2)
        for course in config['courses']:
            self.assertEqual(course['elective_groups'], {'S3 CHE': 'Engineering'})
            self.assertEqual(course['branches'], ['S3 CHE', 'S3 EEN'])

    @unittest.skipUnless(HAS_EXCEL, 'openpyxl not installed')
    def test_parallel_electives_appear_together_in_the_cohort_export(self):
        import openpyxl
        rows = [row(CHE, 2, code, (1, 0, 0), 20) for code in ('ACHL1001', 'ACHL1002')]
        for offering in rows:
            offering[10] = 'Elective'
        source = Path(self.folder) / 'electives.xlsx'
        book = openpyxl.Workbook()
        book.active.append(HEADER)
        for offering in rows:
            book.active.append(offering)
        book.save(source)
        config, _ = build_config(source, dict(BASE, days=['Monday'], hours=[9]))
        result = solve(config)
        self.assertEqual(result['status'], 'valid')
        schedule = result['schedule']
        self.assertEqual({a['hour'] for a in schedule}, {9})
        self.assertEqual(len({a['room'] for a in schedule}), 2)
        self.assertEqual(validate(config, schedule), [])
        out = export_all(config, schedule, self.folder)
        exported = openpyxl.load_workbook(out / 'timetable_by_cohort.xlsx')
        cell = exported['S2 CHE']['B3'].value
        self.assertIn('ACHL1001', cell)
        self.assertIn('ACHL1002', cell)
        self.assertEqual(exported['S2 CHE']['A3'].value, '09:00-09:30')
        self.assertEqual(exported['S2 CHE']['A4'].value, '09:30-10:00')
        self.assertEqual(exported['S2 CHE']['B4'].value, cell)
        self.assertEqual(exported['S2 CHE']['A8'].value, '13:30-14:00')
        exported.close()

    def test_split_faculty_and_labs(self):
        path = write_csv(self.folder, [row(CHE, 1, 'ABCL1001', (3, 0, 6), 60, 2, 'Prof. X; Prof. Y', '2x80')],
                         extra=['Faculty', 'Lecture split'])
        courses = {c['name'].split('[')[1][:-1]: c for c in build_config(path, BASE)[0]['courses']}
        self.assertEqual((courses['Lecture']['hours'], courses['Lecture']['duration']), (3, 1.5))
        self.assertEqual((courses['Lab G1']['hours'], courses['Lab G1']['duration']), (6, 3))
        self.assertEqual(courses['Lab G2']['faculty'], ['Prof. X', 'Prof. Y'])

    def test_each_student_is_in_one_group_per_course(self):
        path = write_csv(self.folder, [row(CHE, 1, 'ABCL1001', (0, 1, 0), 40, 2),
                                       row(CHE, 1, 'ABCL1002', (0, 1, 0), 40, 3)])
        config, _ = build_config(path, BASE)
        info = prepare(config)[0]
        for part in config['groups']['S1 CHE']:
            for code in ('ABCL1001', 'ABCL1002'):
                attending = [n for n, v in info.items() if n.startswith(code) and ('S1 CHE', part) in v['audience']]
                self.assertEqual(len(attending), 1, (part, code, attending))

    def test_placeholder_faculty_and_decimal_semester(self):
        path = write_csv(self.folder, [row(CHE, '3.0', 'ABCL1001', (1, 0, 0), 30, '', 'TBA'),
                                       row(CHE, 3, 'ABCL1002', (1, 0, 0), 30, '', 'N/A')], extra=['Faculty'])
        config, notes = build_config(path, BASE)
        self.assertEqual(list(config['branches']), ['S3 CHE'])
        self.assertTrue(all(c['faculty'] == [] for c in config['courses']))
        self.assertTrue(any('ABCL1001, ABCL1002' in n for n in notes))

    def test_groups_too_large_for_the_lab(self):
        path = write_csv(self.folder, [row(CHE, 1, 'ABCL1001', (0, 0, 2), 60, 1)])
        with self.assertRaisesRegex(ValueError, 'at least 2'):
            build_config(path, BASE)

    @unittest.skipUnless(HAS_EXCEL, 'openpyxl not installed')
    def test_dated_one_off_only_appears_in_its_week_and_on_its_export_date(self):
        import openpyxl
        config = dict(BASE, branches={'S2 CHE': 20},
                      courses=[dict(name='Regular class', branches=['S2 CHE'], hours=1)])
        schedule = [dict(course='Regular class', day='Monday', hour=8, room='R1')]
        start, end = dt.date(2027, 1, 4), dt.date(2027, 1, 17)
        one_off = dict(date='2027-01-11', hour=9, room='R1',
                       course=dict(name='Guest lecture', branches=['S2 CHE'], hours=1, faculty=['Dr. A']))
        calendar = start, end
        check_one_offs(config, schedule, [one_off], calendar)
        first = week_schedule(config, schedule, start, [one_off], calendar)
        second = week_schedule(config, schedule, dt.date(2027, 1, 11), [one_off], calendar)
        self.assertEqual(len(first[1]), 1)
        self.assertEqual([a['date'] for a in second[1]], ['2027-01-11', '2027-01-11'])
        self.assertEqual(validate(*second), [])
        self.assertEqual(len(config['courses']), 1)
        with self.assertRaisesRegex(ValueError, 'Regular class'):
            check_one_offs(config, schedule, [dict(one_off, hour=8)], calendar)
        export = export_all(config, schedule, self.folder, start, end, one_offs=[one_off], week_view=second)
        workbook = openpyxl.load_workbook(export / 'room_schedule_staff.xlsx', read_only=True)
        rows = list(workbook['R1'].values)
        first_monday, second_monday = rows[2], rows[9]
        self.assertIn('Regular class', ' '.join(str(cell) for cell in first_monday))
        self.assertNotIn('Guest lecture', ' '.join(str(cell) for cell in first_monday))
        self.assertIn('Guest lecture', ' '.join(str(cell) for cell in second_monday))
        workbook.close()
        cohort = openpyxl.load_workbook(export / 'timetable_by_cohort.xlsx', read_only=True)
        self.assertEqual(cohort['S2 CHE']['B2'].value, 'Monday 2027-01-11')
        cohort.close()
        self.assertIn('Monday 2027-01-11', (export / 'faculty_csv' / 'Dr. A.csv').read_text())

    @unittest.skipUnless(HAS_EXCEL, 'openpyxl not installed')
    def test_dated_exports_apply_moves_and_cancellations_only_to_their_weeks(self):
        import openpyxl
        config = dict(BASE, branches={'S2 CHE': 20},
                      courses=[dict(name='Regular class', branches=['S2 CHE'], hours=1)])
        schedule = [dict(course='Regular class', day='Monday', hour=8, room='R1', meeting_id='class-1')]
        start, end = dt.date(2027, 1, 4), dt.date(2027, 1, 20)
        changes = {'2027-01-04': {'class-1': dict(day='Tuesday', hour=9, room='R2')},
                   '2027-01-11': {'class-1': None}}
        check_one_offs(config, schedule, [], (start, end), week_changes=changes)
        out = export_all(config, schedule, self.folder, start, end, week_changes=changes)
        workbook = openpyxl.load_workbook(out / 'room_schedule_staff.xlsx', read_only=True)
        try:
            for name, expected_date, expected_time in [('R1', dt.date(2027, 1, 18), '08:00-08:50'),
                                                       ('R2', dt.date(2027, 1, 5), '09:00-09:50')]:
                meetings = [(row[0].date(), ' '.join(str(c) for c in row[2:] if c is not None))
                            for row in workbook[name].iter_rows(min_row=3, values_only=True)
                            if any(c is not None and 'Regular class' in str(c) for c in row[2:])]
                self.assertEqual([day for day, _ in meetings], [expected_date])
                self.assertIn(expected_time, meetings[0][1])
        finally:
            workbook.close()

    @unittest.skipUnless(HAS_EXCEL, 'openpyxl not installed')
    def test_cleared_week_excludes_recurring_classes_but_accepts_new_one_offs(self):
        import openpyxl
        config = dict(BASE, branches={'S2 CHE': 20},
                      courses=[dict(name='Regular class', branches=['S2 CHE'], hours=1)])
        schedule = [dict(course='Regular class', day='Monday', hour=8, room='R1')]
        first, second = dt.date(2027, 1, 4), dt.date(2027, 1, 11)
        end = dt.date(2027, 1, 17)
        cleared = {second}
        self.assertEqual(week_schedule(config, schedule, second, [], cleared_weeks=cleared)[1], [])
        self.assertEqual(len(week_schedule(config, schedule, first, [], cleared_weeks=cleared)[1]), 1)

        one_off = dict(date='2027-01-11', hour=8, room='R1',
                       course=dict(name='Guest lecture', branches=['S2 CHE'], hours=1))
        check_one_offs(config, schedule, [one_off], (first, end), cleared_weeks=cleared)
        view = week_schedule(config, schedule, second, [one_off], (first, end), cleared_weeks=cleared)
        self.assertEqual([a['course'] for a in view[1]], ['Guest lecture'])
        target = export_all(config, schedule, self.folder, first, end, one_offs=[one_off],
                            cleared_weeks=cleared, week_view=view)
        workbook = openpyxl.load_workbook(target / 'room_schedule_staff.xlsx', read_only=True)
        rows = list(workbook['R1'].values)
        first_monday = ' '.join(str(cell) for cell in rows[2])
        second_monday = ' '.join(str(cell) for cell in rows[9])
        self.assertIn('Regular class', first_monday)
        self.assertNotIn('Regular class', second_monday)
        self.assertIn('Guest lecture', second_monday)
        workbook.close()

    @unittest.skipUnless(HAS_EXCEL, 'openpyxl not installed')
    def test_faculty_from_another_sheet_and_every_export(self):
        import openpyxl
        book = openpyxl.Workbook()
        book.active.append(HEADER)
        book.active.append(row(CHE, 1, 'ABCL1001', (2, 1, 0), 30))
        book.active.append(row(CHE, 5, 'ABCL3001', (3, 0, 2), 30))
        names = book.create_sheet('Faculty')
        names.append(['Course Code', 'Faculty'])
        names.append(['ABCL1001', 'Prof. X'])
        names.append(['ABCL3001', 'Prof. X; =Prof. Y'])
        source = Path(self.folder) / 'offerings.xlsx'
        book.save(source)
        config, _ = build_config(source, BASE)
        result = solve(config, attempts=2, seconds=5)
        self.assertEqual(result['status'], 'valid')
        out = export_all(config, result['schedule'], self.folder, dt.date(2027, 1, 4), dt.date(2027, 1, 10))

        rooms = openpyxl.load_workbook(out / 'room_schedule_staff.xlsx')
        self.assertEqual(rooms.sheetnames, ['R1', 'R2', 'LAB'])
        self.assertEqual(rooms['R1'].max_row, 9)  # title, header and seven dates
        self.assertEqual(rooms['R1']['C2'].value, '08:00-08:30')
        faculty = openpyxl.load_workbook(out / 'faculty_schedule.xlsx')
        self.assertEqual(sorted(faculty.sheetnames), ['=Prof. Y', 'All faculty', 'Prof. X'])
        self.assertTrue(all(c.data_type != 'f' for sheet in faculty for r in sheet for c in r))
        self.assertTrue((out / 'timetable_by_cohort.xlsx').exists())
        files = sorted(p.name for p in (out / 'faculty_csv').iterdir())
        self.assertEqual(files, ['Prof. X.csv', 'Prof. Y.csv'])
        with open(out / 'faculty_csv' / 'Prof. X.csv', encoding='utf-8-sig') as handle:
            self.assertEqual({r['Course code'] for r in csv.DictReader(handle)}, {'ABCL1001', 'ABCL3001'})


if __name__ == '__main__':
    unittest.main()
