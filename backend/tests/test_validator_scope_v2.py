"""SQLGlot regression tests; no database/provider required."""
import unittest

from app.database.models import Role
from app.text_to_sql.validator import validate_sql
from app.text_to_sql.engine import TextToSQLEngine

class ScopeTests(unittest.TestCase):
    def test_repeated_alias_in_ctes(self):
        sql=("WITH p AS (SELECT r.payroll_run_id AS id FROM payroll_runs r), "
             "i AS (SELECT r.invoice_run_id AS id FROM invoice_runs r) "
             "SELECT p.id AS p_id,i.id AS i_id FROM p JOIN i ON p.id=i.id")
        self.assertTrue(validate_sql(sql,Role.admin).ok)
    def test_projected_alias_sort(self):
        self.assertTrue(validate_sql("SELECT status,COUNT(*) AS n FROM users GROUP BY status ORDER BY n",Role.admin).ok)
    def test_nested_credential_denied(self):
        self.assertFalse(validate_sql("WITH x AS (SELECT password AS p FROM users) SELECT x.p FROM x",Role.admin).ok)
    def test_derived_credential_denied(self):
        self.assertFalse(validate_sql("SELECT z.p FROM (SELECT password AS p FROM users) z",Role.admin).ok)
    def test_alias_shadow_does_not_hide_credential(self):
        self.assertFalse(validate_sql("SELECT u.password FROM users u WHERE EXISTS (SELECT 1 FROM sites u WHERE u.site_id=1)",Role.admin).ok)
    def test_correlated_subquery(self):
        self.assertTrue(validate_sql("SELECT u.user_id FROM users u WHERE EXISTS (SELECT 1 FROM shift_assignments a WHERE a.user_id=u.user_id)",Role.admin).ok)
    def test_unknown_derived_field(self):
        self.assertFalse(validate_sql("WITH x AS (SELECT user_id FROM users) SELECT x.password FROM x",Role.admin).ok)
    def test_cross_database_denied(self):
        self.assertFalse(validate_sql("SELECT user_id FROM external_db.users",Role.admin).ok)
    def test_natural_join_denied(self):
        self.assertFalse(validate_sql("SELECT s.site_id FROM sites s NATURAL JOIN customers c",Role.admin).ok)
    def test_client_fails_closed(self):
        outcome=TextToSQLEngine().ask("Show all customers",role=Role.client)
        self.assertEqual(outcome.status,"denied")
    def test_guard_ignores_or_bypass(self):
        engine=TextToSQLEngine()
        self.assertFalse(engine._guard_scope_ok("SELECT a.user_id FROM attendance_records a WHERE a.user_id=3 OR 1=1",3,["attendance_records"]))
    def test_guard_correct_alias(self):
        engine=TextToSQLEngine()
        self.assertTrue(engine._guard_scope_ok("SELECT a.user_id FROM attendance_records a WHERE a.user_id=3",3,["attendance_records"]))
    def test_guard_multiple_table_scope(self):
        engine=TextToSQLEngine()
        self.assertFalse(engine._guard_scope_ok("SELECT a.user_id FROM attendance_records a JOIN leave_balances b ON a.user_id=b.user_id WHERE a.user_id=3",3,["attendance_records","leave_balances"]))
