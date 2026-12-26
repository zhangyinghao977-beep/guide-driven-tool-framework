"""Identical physical fixture for the two independent composition controls."""
import sqlite3

def names(d):return tuple(f'{x}_{d:04d}' for x in ('invoice','orders','customer'))

def setup(n):
    db=sqlite3.connect(':memory:',cached_statements=0)
    data=[]
    for d in range(n):
        i,o,c=names(d)
        db.executescript(f"""
        CREATE TABLE {c}(id INTEGER PRIMARY KEY, region TEXT NOT NULL, active INTEGER NOT NULL);
        CREATE TABLE {i}(id INTEGER PRIMARY KEY,customer_id INTEGER,brand TEXT NOT NULL,month INTEGER,amount INTEGER,refund INTEGER);
        CREATE TABLE {o}(id INTEGER PRIMARY KEY,customer_id INTEGER,brand_hint TEXT NOT NULL,month INTEGER,revenue INTEGER,canceled INTEGER);
        """)
        customers=[(x,('East','West','Central')[(x+d)%3],int((x+d)%4!=0)) for x in range(1,7)]
        # 1/2 shared, invoice-only month 3, order-only month 4: explicit absence vs zero.
        invoices=[(j,1+(j*3+d)%6,('A','B','C')[(j+d)%3],1+j%3,
                   (j*107+d*11)%1700+5,int(j%7==0)) for j in range(1,25)]
        orders=[(j,1+(j+d)%6,('A','B','C')[(j*2+d)%3],(1,2,4)[j%3],
                 0 if j%3==2 else (j*79+d*19)%1900+7,int(j%8==0)) for j in range(1,25)]
        db.executemany(f'INSERT INTO {c} VALUES (?,?,?)',customers)
        db.executemany(f'INSERT INTO {i} VALUES (?,?,?,?,?,?)',invoices)
        db.executemany(f'INSERT INTO {o} VALUES (?,?,?,?,?,?)',orders)
        data.append((invoices,orders,customers))
    db.commit();db.execute('PRAGMA query_only=ON');return db,data
