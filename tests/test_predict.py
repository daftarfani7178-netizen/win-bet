import math
import unittest
from engine.predict import predict

class TestPoisson(unittest.TestCase):
    def test_normalized(self):
        for a,b in [(0,0),(1.8,.95),(10,10),(0,10)]:
            p=predict(a,b)
            self.assertAlmostEqual(sum(p[k] for k in ['home','draw','away']),1,places=12)
            self.assertTrue(all(0<=p[k]<=1 for k in ['home','draw','away']))
    def test_symmetry(self):
        a,b=predict(2,1),predict(1,2)
        self.assertAlmostEqual(a['home'],b['away'])
        self.assertAlmostEqual(a['draw'],b['draw'])
    def test_zero(self):
        p=predict(0,0)
        self.assertEqual(p['score'],[0,0]); self.assertEqual(p['draw'],1)
    def test_invalid(self):
        for val in [-1,11,math.nan,math.inf]:
            with self.assertRaises(ValueError): predict(val,1)
    def test_home_advantage_input(self):
        self.assertGreater(predict(2,1)['home'],predict(2,1)['away'])

if __name__=='__main__': unittest.main()
