import dataclasses
import unittest
from sql_benchmark import (generate, build_db, make_cases, records_for, symbol_index, normalize, execute, oracle, ALIAS, Reader, ScopeViolation, prepare, expected_contract)
class TestScaleContracts(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.domains=[generate(i) for i in range(30)]
  cls.db, cls.scale=build_db(cls.domains);cls.cases=make_cases(cls.domains)
 @classmethod
 def tearDownClass(cls):cls.db.close()
 def test_physical(self):
  self.assertEqual((self.scale["physical_tables"],self.scale["physical_columns"],self.scale["registered_actual_fk"]),(90,540,60))
 def test_oracle(self):
  for s,c in zip(self.domains,self.cases):
   c=dataclasses.replace(c,grant=s.d,grant_active=True,request_version=2,published_version=2,join_form="registered")
   for metric in ALIAS:
    self.assertEqual(execute(self.db,s,c,metric),oracle(s,c,metric))
 def test_access(self):
  s=self.domains[0];c=self.cases[0]
  for changed in (dataclasses.replace(c,grant=1),dataclasses.replace(c,grant_active=False),dataclasses.replace(c,request_version=1)):
   with self.assertRaises(ScopeViolation):execute(self.db,s,changed,c.key)
  with self.assertRaises(ScopeViolation):execute(self.db,self.domains[1],c,c.key)
  with self.assertRaises(ScopeViolation):execute(self.db,s,c,"order.id")
 def test_fanout(self):
  for c in (c for c in self.cases if c.join_form=="join_line_direct"):
   s=self.domains[c.d]
   with self.assertRaises(ScopeViolation):execute(self.db,s,c,c.key,unsafe=True)
 def test_exact_no_substring_and_ambiguous(self):
  m,_=symbol_index(records_for(self.domains[0]))
  self.assertEqual(len(m[0]["invoice total"]),2)
  self.assertNotIn(normalize("gross invoice total10"),m[0])
 def test_revision(self):
  s=self.domains[0];a=records_for(s);b=records_for(s,True)
  old,_=symbol_index(a);new,_=symbol_index(b)
  self.assertEqual(a[old[0]["recognized total"][0]].key,"order.gross")
  self.assertEqual(b[new[0]["recognized total"][0]].key,"order.net")
  self.assertEqual(sum(x.document!=y.document for x,y in zip(a,b)),2)
 def test_compiler_corruption(self):
  s=self.domains[0];c=self.cases[0]
  sql,params=prepare(s,c,c.key)
  self.assertEqual(Reader(sql,params).statement(),expected_contract(s,c,c.key))
  badparams=(params[0]+1,*params[1:])
  self.assertNotEqual(Reader(sql,badparams).statement(),expected_contract(s,c,c.key))
if __name__=="__main__":unittest.main()
