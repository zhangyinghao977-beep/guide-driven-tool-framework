"""Heterogeneous physical schemas with explicitly registered shared concepts.

All joins are direct references stored on the anchor table. This is a small
test adapter, not automatic semantic inference or a new production compiler.
"""
from copy import deepcopy
import sqlite3
import unittest
from graph_query import Graph, identifier
from bitmap_graph import UnknownConstraint

# prefix, head/line table name, header fields(id,month,approval,total),
# line fields(id,fk,net,category,quality), approval code
LAYOUTS=(
    ("retail","sales","items",("sale_id","posted_month","status","amount"),("id","sale_ref","net","itemname","status"),"posted"),
    ("finance","invoices","details",("invoice_no","booking_period","approved","gross_amount"),("line_no","invoice_key","amount","description","state"),"Y"),
    ("hospitality","bills","charges",("bill_key","service_month","flag","total_due"),("charge_id","bill_fk","price","category","status"),"closed"),
    ("logistics","shipments","fees",("shipment_id","period","state","value"),("fee_id","shipment_ref","net_fee","fee_type","quality"),"confirmed"),
    ("services","jobs","worklog",("job_number","month","approval_status","total"),("entry","job_ref","billable","service_class","status"),"accepted"),
    ("public","claims","claim_lines",("claim_id","month_code","approved_flag","gross"),("row_id","claim_ref","paid_value","benefit_type","review"),"A"),
    ("new_domain","purchase_headers","purchase_rows",("doc_no","account_period","result","total_amount"),("row_no","document_no","ext_value","item_description","status"),"valid"),
)

def register(db, layout, raw):
    d,h,l,hcols,lcols,approved=layout
    h=f"{d}_{h}";l=f"{d}_{l}"
    h_id,h_month,h_status,h_total=hcols
    l_id,l_fk,l_net,l_category,l_status=lcols
    I=identifier
    db.execute(f"CREATE TABLE {I(h)} ({I(h_id)} INTEGER PRIMARY KEY,{I(h_month)} INTEGER,{I(h_status)} TEXT,{I(h_total)} INTEGER)")
    db.execute(f"CREATE TABLE {I(l)} ({I(l_id)} INTEGER PRIMARY KEY,{I(l_fk)} INTEGER REFERENCES {I(h)}({I(h_id)}),{I(l_net)} INTEGER,{I(l_category)} TEXT,{I(l_status)} TEXT)")
    # Different business domains share semantics, not the physical schema or codes.
    db.executemany(f"INSERT INTO {I(h)} VALUES (?,?,?,?)",
                   [(i,i%5,approved if i%3 else "rejected",100+10*i) for i in range(1,11)])
    db.executemany(f"INSERT INTO {I(l)} VALUES (?,?,?,?,?)",
                   [(2*i+j,i,7*i+j,"A" if j==0 else "B","good" if i%2 else "bad")
                    for i in range(1,11) for j in range(2)])
    db.commit()
    tid=lambda table:"table."+table
    fid=lambda table,col:f"field.{table}.{col}"
    join="join."+d+".header"
    rule="rule."+d+".approved"
    for table,columns,symbols in (
        (h,hcols,(("document_id",),("month",),("approval_state",),("amount","document_amount"))),
        (l,lcols,(("line_id",),("document_fk",),("amount","line_amount"),("item_category",),("quality_state",)))):
        actual={r[1] for r in db.execute(f"PRAGMA table_info({I(table)})")}
        assert actual==set(columns)
        raw["objects"][tid(table)]={"kind":"table","physical":table,"alias":"h" if table==h else "l",
                                     "join_refs":[join] if table==l else []}
        for col,tags in zip(columns,symbols):
            raw["objects"][fid(table,col)]={"kind":"field","physical":col,"symbols":list(tags)}
            raw["edges"].append({"from":fid(table,col),"relation":"belongs_to","to":tid(table)})
    assert any(row[2]==h and row[3]==l_fk and row[4]==h_id for row in db.execute(f"PRAGMA foreign_key_list({I(l)})"))
    raw["objects"][join]={"kind":"join","operator":"eq","cardinality":"many_to_one","join_type":"inner"}
    raw["objects"][rule]={"kind":"predicate","operator":"eq","placement":"on","value":approved}
    for a,rel,b in ((join,"join_left",fid(l,l_fk)),(join,"join_right",fid(h,h_id)),
                    (join,"requires_rule",rule),(rule,"predicate_field",fid(h,h_status))):
        raw["edges"].append({"from":a,"relation":rel,"to":b})
    return (tid(h),tid(l))

def expr(name): return {"symbol":name}

def one_field(graph,table,symbol):
    # This small adapter resolves a known role's local registered fields.
    found=[k for rel,k in graph.back[table] if rel=="belongs_to"
           and symbol in graph.node(k).get("symbols",())]
    assert len(found)==1,(table,symbol,found)
    return found[0]

def query(db,graph,scope,month,category):
    idx=graph.bitmap
    assert len(idx.table_candidates(expr("amount"),scope))==2
    chosen=idx.table_candidates({"op":"and","args":[expr("amount"),expr("item_category")]},scope)
    assert len(chosen)==1
    line=chosen[0]
    amount=one_field(graph,line,"line_amount")
    cat=one_field(graph,line,"item_category")
    # Read the registered join address from the selected table, no global JOIN search.
    join,=graph.node(line)["join_refs"]
    left=graph.one(join,"join_left")
    right=graph.one(join,"join_right")
    head=graph.one(right,"belongs_to")
    assert graph.one(left,"belongs_to")==line and head in scope
    period=one_field(graph,head,"month")
    rule,=graph.related(join,"requires_rule")
    approval=graph.one(rule,"predicate_field")
    assert graph.one(approval,"belongs_to")==head
    deps=graph.dependency_closure([amount,cat,period,join])
    assert {t for t in deps if graph.node(t)["kind"]=="table"}==set(scope)
    I=identifier
    col=lambda field:I(graph.node(graph.one(field,"belongs_to"))["alias"])+"."+I(graph.node(field)["physical"])
    sql=f"SELECT COALESCE(SUM({col(amount)}),0) FROM {I(graph.node(line)['physical'])} l JOIN {I(graph.node(head)['physical'])} h ON {col(left)}={col(right)} AND {col(approval)}=? WHERE {col(period)}=? AND {col(cat)}=?"
    return db.execute(sql,(graph.node(rule)["value"],month,category)).fetchone()[0]

def expected(month,category):
    return sum(7*i+(category=="B") for i in range(1,11) if i%5==month and i%3!=0)

class HeterogeneousSchemaTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.raw={"release":"heterogeneous-v1","objects":{},"edges":[]}
        self.scopes=[register(self.db,layout,self.raw) for layout in LAYOUTS[:6]]
        self.graph=Graph(self.raw)
    def tearDown(self):
        self.db.close()

    def check_layouts(self,graph,scopes):
        for scope in scopes:
            for month in range(5):
                for category in ("A","B"):
                    self.assertEqual(query(self.db,graph,scope,month,category),expected(month,category))

    def test_sixty_actual_sql_cases_and_ambiguous_physical_names(self):
        self.check_layouts(self.graph,self.scopes)
        scope=self.scopes[0]
        self.assertEqual(len(self.graph.bitmap.table_candidates(expr("status"),scope)),2)
        self.assertEqual(self.graph.bitmap.table_candidates(expr("approval_state"),scope),(scope[0],))
        self.assertEqual(self.graph.bitmap.table_candidates(expr("quality_state"),scope),(scope[1],))
        with self.assertRaises(UnknownConstraint):
            self.graph.bitmap.table_candidates(expr("unregistered_synonym"),scope)

    def test_append_seventh_layout_and_replay_old_queries(self):
        old=self.graph
        before=deepcopy(old.objects)
        next_raw=deepcopy(self.raw);next_raw["release"]="heterogeneous-v2"
        added=register(self.db,LAYOUTS[-1],next_raw)
        new=Graph(next_raw)
        self.assertEqual(set(next_raw["objects"])-set(before),{k for k in next_raw["objects"] if "new_domain_" in k or k.startswith(("join.new_domain.","rule.new_domain."))})
        self.assertEqual(old.objects,before)
        for id_,node in before.items():
            self.assertEqual(new.objects[id_],node)
        self.check_layouts(old,self.scopes)
        self.check_layouts(new,self.scopes+[added])
        with self.assertRaises(KeyError):
            old.bitmap.table_candidates(expr("amount"),added)

if __name__=="__main__":
    unittest.main()

