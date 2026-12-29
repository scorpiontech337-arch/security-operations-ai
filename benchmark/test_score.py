from types import SimpleNamespace as Result
import unittest
from score import compare, read_questions, ROOT

class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.a=Result(columns=["x"],rows=[{"x":1},{"x":2},{"x":1}],truncated=False)
        self.b=Result(columns=["y"],rows=[{"y":1.0},{"y":1},{"y":2}],truncated=False)
    def test_multiset_preserves_duplicates(self):
        self.assertEqual(compare(self.a,self.b),"pass")
        self.b.rows.pop()
        self.assertEqual(compare(self.a,self.b),"wrong_result")
    def test_order(self):
        self.assertEqual(compare(self.a,self.b,ordered=True),"wrong_result")
    def test_truncated(self):
        self.b.truncated=True
        self.assertEqual(compare(self.a,self.b),"truncated")
    def test_count(self):
        self.assertEqual(len(read_questions(ROOT/"questions.md")),100)
    def test_null_not_zero(self):
        self.a.rows=[{"x":None}]
        self.b.rows=[{"y":0}]
        self.assertEqual(compare(self.a,self.b),"wrong_result")
