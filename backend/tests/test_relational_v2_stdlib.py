import sqlite3
import unittest
from app.text_to_sql.relational import Compiler, RelationalCatalog, PlanError

def spec(columns, fks=()):
    return {"columns":[{"name":c} for c in columns],
            "foreign_keys":[{"column":a,"referenced_table":t,"referenced_column":b} for a,t,b in fks]}

def ref(a,c):return {"alias":a,"column":c}

class RelationalTests(unittest.TestCase):
    def setUp(self):
        self.catalog=RelationalCatalog({
            "customers":spec(["id","name"]),
            "sites":spec(["id","customer_id"],[("customer_id","customers","id")]),
            "shifts":spec(["id","site_id","required_headcount"],[("site_id","sites","id")]),
        })
        self.catalog.primary_keys["customers"]={"id"}
        self.compiler=Compiler(self.catalog)
        self.plan={"base":{"table":"shifts","alias":"sh"},
                   "joins":[{"left_alias":"sh","left_column":"site_id","right":{"table":"sites","alias":"s"},"right_column":"id"},
                            {"left_alias":"s","left_column":"customer_id","right":{"table":"customers","alias":"c"},"right_column":"id"}],
                   "select":[{"column":ref("c","name"),"as":"customer"},
                             {"column":ref("sh","required_headcount"),"aggregate":"SUM","as":"required"}],
                   "group_by":[ref("c","name")],"order_by":[{"by":"customer"}]}

    def test_three_table_sum(self):
        db=sqlite3.connect(":memory:")
        db.executescript("CREATE TABLE customers(id INTEGER,name TEXT);CREATE TABLE sites(id INTEGER,customer_id INTEGER);CREATE TABLE shifts(id INTEGER,site_id INTEGER,required_headcount INTEGER);INSERT INTO customers VALUES(1,'A'),(2,'B');INSERT INTO sites VALUES(1,1),(2,1),(3,2);INSERT INTO shifts VALUES(1,1,3),(2,2,2),(3,3,4);")
        self.assertEqual(db.execute(self.compiler.compile(self.plan)).fetchall(),[("A",5),("B",4)])

    def test_path(self):
        self.assertEqual([e.target for e in self.catalog.path("shifts","customers")],["sites","customers"])

    def test_denies_unknown_column(self):
        self.plan["select"][0]["column"]=ref("c","password")
        with self.assertRaises(PlanError):self.compiler.compile(self.plan)

    def test_denies_unverified_join(self):
        self.plan["joins"][0]["left_column"]="id"
        with self.assertRaises(PlanError):self.compiler.compile(self.plan)

    def test_denies_missing_group(self):
        self.plan["group_by"]=[]
        with self.assertRaises(PlanError):self.compiler.compile(self.plan)

    def test_denies_fanout_sum(self):
        p={"base":{"table":"customers","alias":"c"},
           "joins":[{"left_alias":"c","left_column":"id","right":{"table":"sites","alias":"s"},"right_column":"customer_id"}],
           "select":[{"column":ref("c","id"),"aggregate":"SUM","as":"bad"}]}
        with self.assertRaises(PlanError):self.compiler.compile(p)

    def test_independent_metric_bundle(self):
        import copy
        q=copy.deepcopy(self.plan)
        q.pop("order_by")
        q["select"]=[{"column":ref("c","id"),"as":"join_key"},{"column":ref("sh","required_headcount"),"aggregate":"SUM","as":"metric_value"}]
        q["group_by"]=[ref("c","id")]
        q2=copy.deepcopy(q)
        q2["select"][1]={"column":ref("sh","id"),"aggregate":"COUNT","distinct":True,"as":"metric_value"}
        plan={"metric_bundle":{"dimension":{"table":"customers","key":"id","attributes":["name"]},
              "metrics":[{"name":"required","query":q},{"name":"shift_count","query":q2}],
              "order_by":[{"by":"id"}]}}
        db=sqlite3.connect(":memory:")
        db.executescript("CREATE TABLE customers(id INTEGER PRIMARY KEY,name TEXT);CREATE TABLE sites(id INTEGER,customer_id INTEGER);CREATE TABLE shifts(id INTEGER,site_id INTEGER,required_headcount INTEGER);INSERT INTO customers VALUES(1,'A'),(2,'B'),(3,'C');INSERT INTO sites VALUES(1,1),(2,1),(3,2);INSERT INTO shifts VALUES(1,1,3),(2,2,2),(3,3,4);")
        self.assertEqual(db.execute(self.compiler.compile(plan)).fetchall(),[(1,"A",5,2),(2,"B",4,1),(3,"C",None,None)])

    def test_metric_bundle_rejects_wrong_grain(self):
        import copy
        q=copy.deepcopy(self.plan)
        q.pop("order_by")
        q["select"][0]["as"]="join_key"
        q["select"][1]["as"]="metric_value"
        plan={"metric_bundle":{"dimension":{"table":"customers","key":"id"},"metrics":[{"name":"required","query":q}]}}
        with self.assertRaises(PlanError):self.compiler.compile(plan)

    def test_literal_does_not_inject(self):
        self.plan["filters"]=[{"column":ref("c","name"),"op":"=","value":"x' OR 1=1 --"}]
        sql=self.compiler.compile(self.plan)
        self.assertNotIn("OR 1=1",sql)
        self.assertIn("CONVERT(X'",sql)

if __name__=="__main__": unittest.main()
