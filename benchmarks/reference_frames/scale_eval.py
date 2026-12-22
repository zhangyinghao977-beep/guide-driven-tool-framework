"""Synthetic reference-frame/Boolean index scaling diagnostic (stdlib only).
Not GeoQuery, not an embedding benchmark, not a production permission system.
Run: python benchmarks/reference_frames/scale_eval.py --sizes 10000 100000 1000000
"""
import argparse
import hashlib
import json
import random
import sqlite3
import statistics
import time
from types import MappingProxyType

FRAMES = MappingProxyType({"open-v1": "opened", "post-v1": "posted",
                            "effective-v1": "posted_or_opened"})
MONTHS = range(12)

def bitmap(rows, n):
    data = bytearray((n + 7) // 8)
    for (i,) in rows:
        data[i >> 3] |= 1 << (i & 7)
    return int.from_bytes(data, "little")

def digest(bits, n):
    return hashlib.sha256(bits.to_bytes((n + 7) // 8, "little")).hexdigest()

def create_source(n):
    db = sqlite3.connect(":memory:")
    db.execute("create table orders(id integer primary key, opened int not null, posted int, region int not null, status int, amount int not null)")
    rng = random.Random(20261222)
    def records():
        for i in range(n):
            opened = rng.randrange(12)
            posted = None if rng.randrange(8) == 0 else (opened + rng.randrange(3)) % 12
            region = rng.randrange(8)
            status = None if rng.randrange(20) == 0 else rng.randrange(4)
            amount = rng.randrange(1, 10000)
            yield i, opened, posted, region, status, amount
    db.executemany("insert into orders values(?,?,?,?,?,?)", records())
    db.commit()
    # Only reads allowed from here on, including during reference switches.
    db.execute("pragma query_only=on")
    return db

def source_digest(db):
    h = hashlib.sha256()
    for row in db.execute("select * from orders order by id"):
        h.update((str(row) + "\n").encode())
    return h.hexdigest()

def build_index(db, n):
    keys = [(axis, v) for axis, values in
            (("opened", MONTHS), ("posted", [*MONTHS, None]),
             ("region", range(8)), ("status", [0, 1, 2, 3, None]))
            for v in values]
    data = {k: bytearray((n + 7) // 8) for k in keys}
    for i, opened, posted, region, status in db.execute(
            "select id,opened,posted,region,status from orders"):
        for key in (("opened", opened), ("posted", posted),
                    ("region", region), ("status", status)):
            data[key][i >> 3] |= 1 << (i & 7)
    return MappingProxyType({k: int.from_bytes(v, "little") for k, v in data.items()})

def month(index, frame, m):
    mode = FRAMES[frame]
    if mode == "posted_or_opened":
        return index["posted", m] | (index["posted", None] & index["opened", m])
    return index[mode, m]

def query(index, frame, m, region_a, region_b):
    # AND / OR / bounded NOT. Unknown status is not silently treated as non-cancelled.
    allowed = index["region", region_a] | index["region", region_b]
    known = index["status", 0] | index["status", 1] | index["status", 2] | index["status", 3]
    universe = allowed & known
    return universe & month(index, frame, m) & (universe ^ (universe & index["status", 2]))

def independent_sql(db, n, frame, m, a, b):
    # Independent SQL predicates; does not use index, set expressions, or computed ids.
    date = {"open-v1": "opened", "post-v1": "posted",
            "effective-v1": "coalesce(posted, opened)"}[frame]
    return bitmap(db.execute(f"select id from orders where {date}=? and region in (?,?) and status<>2",
                             (m, a, b)), n)

def median_ms(fn, repeats):
    times = []
    for _ in range(repeats):
        t = time.perf_counter()
        fn()
        times.append((time.perf_counter()-t)*1000)
    return round(statistics.median(times), 4)

def test(n):
    db = create_source(n)
    before = source_digest(db)
    t = time.perf_counter()
    idx = build_index(db, n)
    build_s = time.perf_counter()-t
    # Every monthly axis has its own base relation; shared immutable postings are not rewritten.
    original = dict(idx)
    cases = [(m, m % 8, (m+3) % 8) for m in MONTHS]
    expected, counts, signatures = {}, {}, {}
    for frame in FRAMES:
        counts[frame] = []
        for m, a, b in cases:
            got = query(idx, frame, m, a, b)
            ref = independent_sql(db, n, frame, m, a, b)
            assert got == ref, (n, frame, m)
            expected[frame, m] = got
            counts[frame].append(got.bit_count())
        signatures[frame] = digest(expected[frame, 0], n)
    # Independent full materialization of new frame's entire monthly index from source.
    # Builds only the projected month layer; not a full knowledge base rebuild.
    def rebuild_effective():
        return {m: bitmap(db.execute("select id from orders where coalesce(posted,opened)=?", (m,)), n)
                for m in MONTHS}
    t = time.perf_counter()
    full = rebuild_effective()
    rebuild_ms = (time.perf_counter()-t)*1000
    assert all(month(idx, "effective-v1", m) == full[m] for m in MONTHS)
    projection_ms = median_ms(lambda: [month(idx, "effective-v1", m) for m in MONTHS], 20)
    # Switch back and interleave frames: neither scope nor status postings may change.
    for frame in ("open-v1", "post-v1", "effective-v1", "open-v1"):
        assert all(query(idx, frame, m, a, b) == expected[frame, m] for m,a,b in cases)
    assert all(idx[k] is v for k,v in original.items())
    assert source_digest(db) == before
    # Negative controls: date switches should materially change results, unrestricted NOT leaks.
    changed = sum((expected["open-v1", m] ^ expected["post-v1", m]).bit_count() for m in MONTHS)
    assert changed > 0
    leak = ((1 << n)-1) ^ idx["status", 2]
    authorized = idx["region", 0] | idx["region", 3]
    assert (leak & ~authorized).bit_count() > 0
    assert not (query(idx, "open-v1", 0, 0, 3) & ~authorized)
    assert not (query(idx, "open-v1", 0, 0, 3) & idx["status", None])
    q_ms = median_ms(lambda: query(idx, "effective-v1", 0, 0, 3), 100)
    scan_ms = median_ms(lambda: independent_sql(db, n, "effective-v1", 0, 0, 3), 5)
    result = dict(rows=n, base_relations=len(idx), initial_build_seconds=round(build_s,4),
                  initial_memberships=4*n, projected_postings_bytes=len(idx)*((n+7)//8),
                  reference_switch_base_rows_reencoded=0, reference_switch_base_postings_changed=0,
                  exact_sql_checks=36, replay_checks=48, projected_month_checks=12,
                  switched_membership_symmetric_differences=changed,
                  unsafe_not_outside_scope=(leak & ~authorized).bit_count(),
                  source_sha256=before, first_month_result_sha256=signatures,
                  first_month_counts={k:v[0] for k,v in counts.items()},
                  projected_12_month_ms=projection_ms, full_12_month_sql_rebuild_ms=round(rebuild_ms,4),
                  bitmap_query_ms=q_ms, sql_scan_and_bitmap_ms=scan_ms)
    db.close()
    return result

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[10000,100000,1000000])
    args = parser.parse_args()
    for n in args.sizes:
        print(json.dumps(test(n), ensure_ascii=False), flush=True)

