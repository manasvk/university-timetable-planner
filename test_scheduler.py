import unittest,json,copy
from pathlib import Path
from scheduler import solve,validate,prepare
class Tests(unittest.TestCase):
    def setUp(self): self.c=json.loads(Path(__file__).with_name('example.json').read_text())
    def test_sample(self):
        r=solve(self.c,attempts=3); self.assertEqual(r['status'],'valid'); self.assertEqual(len(r['schedule']),39); self.assertEqual(validate(self.c,r['schedule']),[])
    def test_capacity(self):
        self.c['rooms']={'tiny':20}
        with self.assertRaises(ValueError): prepare(self.c)
    def test_lunch(self):
        self.c['hours'].append(12)
        with self.assertRaises(ValueError): prepare(self.c)
    def test_cross_branch(self):
        self.c['courses'][3]['student_ids']=['X']; self.c['courses'][6]['student_ids']=['X']; _,g,_=prepare(self.c); self.assertIn('Electronics',g['DSA'])
        r=solve(self.c,attempts=2); self.assertEqual(r['status'],'valid'); self.assertFalse(validate(self.c,r['schedule']))
    def test_duplicate(self):
        r=solve(self.c,attempts=1); s=r['schedule']; self.assertTrue(validate(self.c,s+[s[0]]))
    def test_infeasible(self):
        c={'branches':{'A':10,'B':10,'C':10},'rooms':{'R1':20,'R2':20},'days':['Monday'],'hours':[9,10],'courses':[{'name':'AB','branches':['A','B'],'hours':1},{'name':'BC','branches':['B','C'],'hours':1},{'name':'AC','branches':['A','C'],'hours':1}]}
        self.assertEqual(solve(c,attempts=1)['status'],'infeasible')
if __name__=='__main__': unittest.main()
