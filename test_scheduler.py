import unittest,json,copy
from pathlib import Path
from scheduler import solve,validate,prepare,display_hours
from editing import ScheduleEditor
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
    def test_sessions_must_finish_by_8_pm(self):
        config = dict(self.c, days=['Monday'], hours=[18, 19, 20, 21],
                      courses=[dict(self.c['courses'][0], hours=1.5, duration=1.5)])
        course = config['courses'][0]['name']
        info, _, _ = prepare(config)
        self.assertIn(('Monday', 18.5), info[course]['starts'])
        self.assertNotIn(('Monday', 19), info[course]['starts'])
        self.assertEqual(max(display_hours(config)), 19.5)
        result = solve(config, attempts=1)
        self.assertEqual(result['status'], 'valid')
        self.assertLessEqual(result['schedule'][0]['hour'] + 1.5, 20)
        conflicts, _ = ScheduleEditor(config).availability(course, 'Monday', 19)
        self.assertTrue(any('ends at 20:00' in message for message in conflicts))
    def test_aligns_elective_alternatives_and_separate_lab_groups(self):
        config = dict(
            days=['Monday', 'Tuesday'], hours=[9, 10, 14, 15, 16], branches={'Energy': 40},
            groups={'Energy': {'A': 20, 'B': 20}}, rooms={'R1': 40, 'R2': 40, 'L1': 20, 'L2': 20},
            room_types={'L1': 'lab', 'L2': 'lab'},
            courses=[
                dict(name='Psychology [Lecture]', branches=['Energy'], hours=2,
                     elective_groups={'Energy': 'Humanities'}),
                dict(name='Environment [Lecture]', branches=['Energy'], hours=2,
                     elective_groups={'Energy': 'Humanities'}),
                dict(name='Thermodynamics [Lab]', branches=['Energy'], hours=2, duration=2,
                     room_type='lab', groups={'Energy': ['A']}),
                dict(name='Materials [Lab]', branches=['Energy'], hours=2, duration=2,
                     room_type='lab', groups={'Energy': ['B']}),
            ],
        )
        result = solve(config, attempts=3)
        self.assertEqual(result['status'], 'valid')
        self.assertEqual(validate(config, result['schedule']), [])
        starts = {}
        for meeting in result['schedule']:
            starts.setdefault(meeting['course'], set()).add((meeting['day'], meeting['hour']))
        self.assertEqual(starts['Psychology [Lecture]'], starts['Environment [Lecture]'])
        self.assertEqual(starts['Thermodynamics [Lab]'], starts['Materials [Lab]'])
        self.assertEqual(result['quality']['parallel_pairs'], 3)

        config['rooms'].pop('R2')
        result = solve(config, attempts=3)
        self.assertEqual(result['status'], 'valid')
        self.assertEqual(validate(config, result['schedule']), [])
        self.assertEqual(result['quality']['parallel_pairs'], 1)
    def test_cross_branch(self):
        self.c['courses'][3]['student_ids']=['X']; self.c['courses'][6]['student_ids']=['X']; _,g,_=prepare(self.c); self.assertIn('Electronics',g['DSA'])
        r=solve(self.c,attempts=2); self.assertEqual(r['status'],'valid'); self.assertFalse(validate(self.c,r['schedule']))
    def test_duplicate(self):
        r=solve(self.c,attempts=1); s=r['schedule']; self.assertTrue(validate(self.c,s+[s[0]]))
    def test_infeasible(self):
        c={'branches':{'A':10,'B':10,'C':10},'rooms':{'R1':20,'R2':20},'days':['Monday'],'hours':[9,10],'courses':[{'name':'AB','branches':['A','B'],'hours':1},{'name':'BC','branches':['B','C'],'hours':1},{'name':'AC','branches':['A','C'],'hours':1}]}
        self.assertEqual(solve(c,attempts=1)['status'],'infeasible')
if __name__=='__main__': unittest.main()
