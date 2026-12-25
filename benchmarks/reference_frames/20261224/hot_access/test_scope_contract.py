"""Regression for unknown-key poisoning and registered empty selections."""
import pathlib, sys, tempfile, unittest

# Support both an isolated run.py replay and direct root-level unittest.
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
for parent in HERE.parents:
    if (parent / "prototype" / "graph_query.py").is_file():
        sys.path.insert(0, str(parent / "prototype"))
        break
import benchmark as B
import coded_access as C

class ScopeContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=B.generate()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        original_db = B.DB
        cls.addClassCleanup(setattr, B, "DB", original_db)
        B.DB = pathlib.Path(cls.tmp.name) / "knowledge.sqlite3"
        B.create_db(cls.rows)
        cls.graph=B.graph_load(True)
        cls.posts,cls.universe,cls.records=C.build_compact('coded_hot')

    def test_legal_queries_match(self):
        for q in B.inputs():
            expected=B.oracle(self.rows,q)
            with self.subTest(q=q['id']):
                self.assertEqual(B.sql(q),expected)
                self.assertEqual([self.graph.node(k)['row'] for k in B.locate(self.graph,q)],expected)
                ids=C.locate_codes(self.posts,self.universe,q)
                self.assertEqual([self.records[i] for i in ids],expected)
                self.assertEqual(B.fetch_codes(ids),expected)

    def test_unknown_values_rejected_consistently(self):
        for q in ({'domain':[999],'typ':None,'site':None},
                  {'domain':[0],'typ':['Z'],'site':None},
                  {'domain':[0],'typ':[],'site':['UNKNOWN']},
                  {'domain':[True],'typ':None,'site':None},
                  {'domain':[],'typ':None,'site':['UNKNOWN']}):
            for fn in (B.sql,lambda x:B.locate(self.graph,x),lambda x:C.locate_codes(self.posts,self.universe,x)):
                with self.assertRaises(B.UnknownScope):fn(q)

    def test_registered_empty(self):
        q={'domain':[],'typ':['A'],'site':['E']}
        self.assertEqual(B.sql(q),[])
        self.assertEqual(B.locate(self.graph,q),())
        self.assertEqual(C.locate_codes(self.posts,self.universe,q),[])

    def test_unknown_flood_readonly(self):
        original=len(self.posts)
        for i in range(1000,11000):
            with self.assertRaises(B.UnknownScope):
                C.locate_codes(self.posts,self.universe,{'domain':[i],'typ':None,'site':None})
        self.assertEqual(len(self.posts),original)
        with self.assertRaises(TypeError):self.posts['domain',1000]=0

if __name__=='__main__':unittest.main()
