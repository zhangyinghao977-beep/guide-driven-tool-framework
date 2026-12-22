"""Exhaustive 16-plane addressing for 54,000 registered IDs. Stdlib only."""
import time
import json

def construct(n):
    width=(n-1).bit_length()
    arrays=[bytearray((n+7)//8) for _ in range(width)]
    for i in range(n):
        for bit, arr in enumerate(arrays):
            if i & (1<<bit):
                arr[i//8] |= 1<<(i%8)
    return tuple(int.from_bytes(a,"little") for a in arrays)

def locate(code, planes, active):
    if code<0 or code>=1<<len(planes):
        return 0
    for bit,p in enumerate(planes):
        active &= p if (code>>bit)&1 else ~p
    return active

def main(n=54000):
    t=time.perf_counter()
    planes=construct(n)
    build_ms=(time.perf_counter()-t)*1000
    universe=(1<<n)-1
    t=time.perf_counter()
    for code in range(1<<len(planes)):
        assert locate(code,planes,universe)==((1<<code) if code<n else 0),code
    all_ms=(time.perf_counter()-t)*1000
    deleted=n//2
    active=universe & ~(1<<deleted)
    assert locate(deleted,planes,active)==0
    assert locate(deleted-1,planes,active)==(1<<(deleted-1))
    assert locate(n,planes,active)==0
    print(json.dumps(dict(fields=n,planes=len(planes),possible_codes=1<<len(planes),
                          exact_active=n,empty_unused=(1<<len(planes))-n,
                          plane_payload_bytes=len(planes)*((n+7)//8),
                          build_ms=round(build_ms,3),all_codes_ms=round(all_ms,3),
                          active_mask_bytes=(n+7)//8,withdrawal_check=True)))
if __name__=="__main__":
    main()

