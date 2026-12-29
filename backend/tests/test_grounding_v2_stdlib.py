import unittest
from app.rag.grounding import evidence_check

class EvidenceTests(unittest.TestCase):
    chunks=[{"text":"Annual leave is 14 days."},{"text":"Sick leave is 21 days."}]
    def test_valid_marker_not_treated_as_answer_number(self):
        self.assertTrue(evidence_check("14 days [1]",self.chunks)[0])
    def test_uncited_number_rejected(self):
        self.assertFalse(evidence_check("21 days [1]",self.chunks)[0])
    def test_missing_citation_rejected(self):
        self.assertFalse(evidence_check("14 days",self.chunks)[0])
    def test_invalid_citation_rejected(self):
        self.assertFalse(evidence_check("14 days [1] [3]",self.chunks)[0])
    def test_hybrid_number(self):
        self.assertTrue(evidence_check("You have 9 days. Policy grants 14 [1]",self.chunks,extra_numbers={"9"})[0])
    def test_db_only(self):
        self.assertTrue(evidence_check("Count 15",[],extra_numbers={"15"})[0])
    def test_db_hallucination(self):
        self.assertFalse(evidence_check("Count 20",[],extra_numbers={"15"})[0])
