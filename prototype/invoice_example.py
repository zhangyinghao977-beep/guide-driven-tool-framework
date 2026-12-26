"""Synthetic invoice expansion: same installed query Tool, new knowledge only."""
import sqlite3
from capability_adapters import query_capability
from graph_query import Grant

FIELDS=frozenset("field.invoice."+f for f in ("invoice_id","amount","active","refund","branch","month"))
METRICS=frozenset("metric.invoice."+m for m in ("valid_amount","document_count","refund_amount"))
GRANT=Grant(FIELDS,("North",),METRICS,frozenset({"dimension.invoice.total"}),frozenset())
def create_table(db,name,offset=0):
    db.execute(f"CREATE TABLE {name}(invoice_id INTEGER PRIMARY KEY,amount INTEGER,active INTEGER,refund INTEGER,branch TEXT,month TEXT)")
    rows=[(1,100+offset,1,0,"North","2026-01"),
          (2,200+offset,0,0,"North","2026-01"),
          (3,400+offset,1,1,"North","2026-01"),
          (4,1000+offset,1,0,"South","2026-01"),
          (5,2000+offset,1,0,"North","2026-02")]
    db.executemany(f"INSERT INTO {name} VALUES (?,?,?,?,?,?)",rows)
    return rows

def register(runtime,actor="alice"):
    db=sqlite3.connect(":memory:")
    create_table(db,"invoice")
    db.execute("PRAGMA query_only=ON")
    runtime.register("invoice.query",query_capability(lambda:(db,{actor:GRANT})))
    return db
