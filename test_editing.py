import unittest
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
if __name__=='__main__': unittest.main()
