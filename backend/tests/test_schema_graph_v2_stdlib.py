"""Offline V2 graph and language tests, independent of service dependencies."""
import unittest
from app.text_to_sql.schema_graph import shortest_path, expand_graph, tokens, schema_budget
from app.workflows.language import detect_language, expand_roman_urdu

class GraphTests(unittest.TestCase):
    graph = {"customer": ["site"], "site": ["customer", "shift"], "shift": ["site", "assignment"],
             "assignment": ["shift"]}
    def test_complete_path(self):
        self.assertEqual(shortest_path(self.graph.get, "customer", "assignment", set(self.graph)),
                         ["customer", "site", "shift", "assignment"])
    def test_forbidden_bridge(self):
        self.assertIsNone(shortest_path(self.graph.get, "customer", "assignment", {"customer", "assignment"}))
    def test_budget_does_not_cut_path(self):
        self.assertEqual(expand_graph(["customer", "assignment"], {}, self.graph.get, set(self.graph), 3), ["customer"])
    def test_plural(self):
        self.assertIn("employee", tokens("employees"))
    def test_adaptive_budget(self):
        self.assertEqual(schema_budget("compare per site and per customer", 6), 24)
    def test_roman_urdu(self):
        self.assertEqual(detect_language("mjhy ktne guards hain btao"), "roman_urdu")
        self.assertIn("how many", expand_roman_urdu("ktne guards hain"))
    def test_urdu(self):
        self.assertEqual(detect_language("کتنے گارڈ ہیں؟"), "urdu")
    def test_english(self):
        self.assertEqual(detect_language("List assigned guards by site"), "english")

if __name__ == "__main__":
    unittest.main()
