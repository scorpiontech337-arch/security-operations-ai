import json
import unittest
from offline_reference_check import ROOT,CATALOG,shadow,mysql_subset,translate,tuples,run

class ReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=json.loads(CATALOG.read_text())
        cls.refs=json.loads((ROOT/"reference_draft.json").read_text())
    def test_every_reference_has_columns(self):
        self.assertEqual(set(self.refs),{str(i) for i in range(1,101)})
        for ref in self.refs.values():
            self.assertTrue(ref["columns"])
    def test_empty_schema_execution(self):
        conn=shadow(self.catalog)
        try: self.assertEqual(run(self.refs,conn,"2026-12-29"),{"executed":100})
        finally: conn.close()
    def test_mysql_literal_parser(self):
        self.assertEqual(list(tuples("(1,'a,b','escaped\\\' quote',NULL), (2,'two',NULL,3.5);",0)),
                         [[1,"a,b","escaped' quote",None],[2,"two",None,3.5]])
    def test_mysql_literal_parser_rejects_expression(self):
        with self.assertRaises(ValueError):list(tuples("(NOW());",0))
    def test_independent_customer_totals(self):
        # Synthetic control: 2 feedback rows × 3 visits × 4 incidents
        # must not multiply any count or change the average.
        conn=shadow(self.catalog)
        conn.execute("PRAGMA query_only=OFF")
        conn.execute("INSERT INTO customers(customer_id) VALUES (1)")
        conn.execute("INSERT INTO sites(site_id,customer_id) VALUES (10,1)")
        conn.executemany("INSERT INTO worker_feedback(worker_feedback_id,customer_id,stars) VALUES (?,?,?)",[(1,1,3),(2,1,5)])
        conn.executemany("INSERT INTO visitor_logs(visitor_log_id,site_id,check_in_at) VALUES (?,?,?)",[(n,10,"2026-01-01") for n in range(1,4)])
        conn.executemany("INSERT INTO site_incidents(site_incident_id,customer_id) VALUES (?,?)",[(n,1) for n in range(1,5)])
        conn.execute("PRAGMA query_only=ON")
        mysql_subset(conn)
        self.assertEqual(conn.execute(translate(self.refs["100"]["sql"],"2026-12-29")).fetchall(),[(1,4.0,3,4)])
        conn.close()
