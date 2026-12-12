import unittest
import json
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

if __name__=='__main__': unittest.main()
