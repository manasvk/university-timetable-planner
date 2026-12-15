import unittest
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch
from calendar_schedule import identify_meetings, week_schedule
from editing import ScheduleEditor
from scheduler import solve, validate
class EditingTests(unittest.TestCase):
    def setUp(self):
        self.c={'branches':{'A':20,'B':20},'rooms':{'small':20,'large':40},'days':['Mon','Tue'],'hours':[9,10], 'courses':[{'name':'Shared','branches':['A','B'],'hours':1},{'name':'A only','branches':['A'],'hours':1},{'name':'B only','branches':['B'],'hours':1}]}
        self.e=ScheduleEditor(self.c)
    def test_conflicts(self):
        self.e.place('Shared','Mon',9,'large')
        conflicts,rooms=self.e.availability('A only','Mon',9)
        self.assertIn('Shared',conflicts); self.assertTrue(rooms['large'])
        with self.assertRaises(ValueError): self.e.place('A only','Mon',9,'small')
        self.assertEqual(len(self.e.schedule),1)
    def test_capacity_lunch(self):
        for h,r in [(9,'small'),(12,'large')]:
            with self.assertRaises(ValueError): self.e.place('Shared','Mon',h,r)
    def test_move_undo_remove(self):
        self.e.place('Shared','Mon',9,'large'); self.e.place('Shared','Tue',10,'large',0)
        self.assertEqual(self.e.schedule[0]['day'],'Tue'); self.e.remove(0); self.assertEqual(self.e.remaining()['Shared'],1); self.e.undo(); self.e.undo(); self.assertEqual(self.e.schedule[0]['day'],'Mon')
    def test_generated(self):
        e=ScheduleEditor(self.c,solve(self.c,seconds=1)['schedule']); self.assertFalse(e.remaining())
        with self.assertRaises(ValueError): e.place('Shared','Tue',10,'large')

    def test_add_course_checks_conflicts_without_changing_the_timetable(self):
        self.e.place('Shared', 'Mon', 9, 'large')
        course = dict(name='Guest lecture', branches=['A'], hours=1)
        preview = self.e.preview_course(course)
        conflicts, rooms = preview.availability(course['name'], 'Mon', 9)
        self.assertIn('Shared', conflicts)
        self.assertIn('Occupied by Shared', rooms['large'])
        with self.assertRaisesRegex(ValueError, 'Shared'):
            self.e.add_course(course, 'Mon', 9, 'small')
        self.assertNotIn(course['name'], self.e.courses)
        self.assertEqual(len(self.e.schedule), 1)
        self.assertTrue(self.e.undo())
        self.assertEqual(self.e.schedule, [])

    def test_new_course_round_trips_and_undo_removes_definition_and_placement(self):
        course = dict(name='Guest lab', branches=['A'], hours=2, duration=2)
        self.e.add_course(course, 'Mon', 9, 'small')
        saved = json.loads(json.dumps(dict(config=self.e.config, schedule=self.e.schedule)))
        reopened = ScheduleEditor(**saved)
        self.assertEqual(reopened.courses[course['name']]['duration'], 2)
        self.assertNotIn(course['name'], reopened.remaining())
        with self.assertRaisesRegex(ValueError, 'requirement already met'):
            reopened.place(course['name'], 'Tue', 9, 'small')
        self.e.place('Shared', 'Tue', 9, 'large')
        self.assertTrue(self.e.undo())
        self.assertIn(course['name'], self.e.courses)
        self.assertTrue(self.e.undo())
        self.assertNotIn(course['name'], self.e.courses)
        self.assertEqual(self.e.schedule, [])
        self.assertEqual(self.e.config, self.c)

    def test_new_course_can_have_remaining_meetings(self):
        course = dict(name='New module', branches=['A'], hours=2)
        self.e.add_course(course, 'Mon', 9, 'small')
        self.assertEqual(self.e.remaining()[course['name']], 1)
        self.e.place(course['name'], 'Tue', 9, 'small')
        self.assertNotIn(course['name'], self.e.remaining())

    def test_swap_is_validated_together_and_undoes_in_one_step(self):
        editor = ScheduleEditor(self.c)
        editor.place('Shared', 'Mon', 9, 'large')
        editor.place('A only', 'Tue', 9, 'small')
        before = [dict(a) for a in editor.schedule]
        with self.assertRaisesRegex(ValueError, '20 seats for 40 students'):
            editor.rearrange({0: ('Tue', 9, 'small'), 1: ('Mon', 9, 'large')})
        self.assertEqual(editor.schedule, before)
        editor.rearrange({0: ('Tue', 9, 'large'), 1: ('Mon', 9, 'small')})
        self.assertEqual([a['day'] for a in editor.schedule], ['Tue', 'Mon'])
        self.assertTrue(editor.undo())
        self.assertEqual(editor.schedule, before)

    def test_reschedule_all_blockers_before_committing(self):
        editor = ScheduleEditor(self.c)
        editor.place('Shared', 'Mon', 9, 'large')
        editor.place('A only', 'Tue', 9, 'large')
        editor.place('B only', 'Tue', 9, 'small')
        before = [dict(a) for a in editor.schedule]
        target = ('Tue', 9, 'large')
        blockers = editor.move_blockers(0, *target)
        self.assertEqual(blockers, [1, 2])
        with self.assertRaisesRegex(ValueError, 'B only'):
            editor.rearrange({0: target, 1: ('Mon', 9, 'large')})
        draft = editor.preview_moves({0: target}, blockers)
        self.assertEqual(draft.remaining(), {'A only': 1, 'B only': 1})
        self.assertEqual(editor.schedule, before)
        editor.rearrange({0: target, 1: ('Mon', 9, 'large'), 2: ('Mon', 9, 'small')})
        self.assertEqual(validate(self.c, editor.schedule), [])
        self.assertTrue(editor.undo())
        self.assertEqual(editor.schedule, before)

    def test_recurring_class_dragged_in_partial_week_targets_the_recurring_meeting(self):
        from desktop import App

        self.e.place('A only', 'Mon', 9, 'small')
        self.e.place('Shared', 'Tue', 10, 'large')
        self.e.schedule = identify_meetings(self.e.schedule)
        semester = date(2027, 1, 5), date(2027, 1, 15)
        week = date(2027, 1, 4)
        event = dict(date='2027-01-05', hour=9, room='small',
                     course=dict(name='Guest', branches=['B'], hours=1))
        dated = ScheduleEditor(*week_schedule(self.c, self.e.schedule, week, [event], semester))
        app = SimpleNamespace(
            busy=False, active_week=week, editor=dated, recurring=self.e,
            grid_slot=lambda x, y: ('Tue', 10), card_at=lambda x, y: 0 if x == 0 else 1,
            canvas=Mock(), drop_target=lambda event: ('Tue', 9), cancel_drag=Mock(), manual=Mock(),
            generated_config=dated.config, week_changes={}, week_history={}, cleared_weeks=set(),
            one_offs=[event], semester=semester, show_week=Mock(), status=Mock(),
        )
        app.change_week = lambda *args: App.change_week(app, *args)
        app.split_week_events = lambda: App.split_week_events(app)
        app.edit_week_meetings = lambda moves: App.edit_week_meetings(app, moves)
        App.press_grid(app, SimpleNamespace(x=0, y=0))
        self.assertEqual(app.drag['index'], 0)
        app.drag['moved'] = True
        with patch('desktop.MoveDialog') as dialog:
            App.release_grid(app, SimpleNamespace(x=20, y=0))
        dialog.assert_called_once_with(app, 0, ('Tue', 9, 'large'), exchange=1)
        app.edit_week_meetings({0: ('Tue', 9, 'large'), 1: ('Tue', 10, 'small')})
        _, edited = week_schedule(self.c, self.e.schedule, week, app.one_offs, semester,
                                  week_changes=app.week_changes)
        self.assertEqual([(a['course'], a['hour']) for a in edited], [('Shared', 9), ('Guest', 10)])
        self.assertEqual(self.e.schedule[1]['hour'], 10)
        saved = json.loads(json.dumps(dict(schedule=self.e.schedule, week_changes=app.week_changes)))
        self.assertEqual(identify_meetings(saved['schedule']), self.e.schedule)
        _, reopened = week_schedule(self.c, saved['schedule'], week, app.one_offs, semester,
                                    week_changes=saved['week_changes'])
        self.assertEqual(reopened, edited)
        self.e.place('Shared', 'Tue', 9, 'large', 1)
        _, following = week_schedule(self.c, self.e.schedule, date(2027, 1, 11), app.one_offs, semester,
                                      week_changes=app.week_changes)
        self.assertEqual(next(a['hour'] for a in following if a['course'] == 'Shared'), 9)
        self.e.undo()
        App.undo(app)
        self.assertEqual(app.week_changes, {})
        self.assertEqual(app.one_offs, [event])

    def test_recurring_edit_rolls_back_when_it_conflicts_with_a_one_off(self):
        from desktop import App

        self.e.place('Shared', 'Tue', 10, 'large')
        semester = date(2027, 1, 4), date(2027, 1, 15)
        event = dict(date='2027-01-12', hour=9, room='small',
                     course=dict(name='Guest', branches=['A'], hours=1))
        dated = ScheduleEditor(*week_schedule(self.c, self.e.schedule, semester[0], [event], semester))
        app = SimpleNamespace(recurring=self.e, editor=dated, one_offs=[event], semester=semester,
                              cleared_weeks=set(), week_changes={}, generated_config=dated.config,
                              result={'schedule': dated.schedule})
        with self.assertRaisesRegex(ValueError, 'Week of 2027-01-11'):
            App.edit_recurring(app, self.e.rearrange, {0: ('Tue', 9, 'large')})
        self.assertEqual(self.e.schedule[0]['hour'], 10)
        self.assertIs(app.generated_config, dated.config)
        self.assertIs(app.result['schedule'], dated.schedule)

if __name__=='__main__': unittest.main()
