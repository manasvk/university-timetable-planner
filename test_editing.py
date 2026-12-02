import unittest
import json
from editing import ScheduleEditor
from scheduler import solve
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

if __name__=='__main__': unittest.main()
