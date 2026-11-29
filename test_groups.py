import unittest,json
from pathlib import Path
from scheduler import prepare,validate
from editing import ScheduleEditor
class GroupTests(unittest.TestCase):
 def setUp(self):
  self.c={'branches':{'CSE':40},'groups':{'CSE':{'A':20,'B':20}},'rooms':{'R':40,'R2':40,'L':20},'room_types':{'L':'lab'},'days':['Monday','Friday'],'hours':[9,10,11,14,15], 'courses':[{'name':'Lecture','branches':['CSE'],'hours':1},{'name':'T A','branches':['CSE'],'hours':1,'groups':{'CSE':['A']}},{'name':'T B','branches':['CSE'],'hours':1,'groups':{'CSE':['B']}},{'name':'Lab A','branches':['CSE'],'hours':2,'duration':2,'room_type':'lab','groups':{'CSE':['A']}}]}
  self.e=ScheduleEditor(self.c)
 def test_parallel(self):
  self.e.place('T A','Monday',9,'R');self.e.place('T B','Monday',9,'R2');self.assertRaises(ValueError,self.e.place,'Lecture','Monday',9,'R')
 def test_lab(self):
  self.assertRaises(ValueError,self.e.place,'Lab A','Monday',9,'R');self.e.place('Lab A','Monday',9,'L');self.assertRaises(ValueError,self.e.place,'T A','Monday',10,'R');self.e.place('T B','Monday',10,'R');self.assertEqual(self.e.remaining().get('Lab A'),None)
 def test_closed(self):
  for d,h in [('Monday',11),('Friday',11),('Friday',14)]:self.assertRaises(ValueError,self.e.place,'Lab A',d,h,'L')
 def test_dataset(self):
  p=Path(__file__).with_name('btech_generated.json');x=json.loads(p.read_text());self.assertFalse(validate(x['config'],x['schedule']));self.assertFalse(ScheduleEditor(x['config'],x['schedule']).remaining())
