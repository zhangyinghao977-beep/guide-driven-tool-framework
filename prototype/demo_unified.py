"""Cross-capability minimal loop, with deliberate late registration of a fourth Tool."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unified_host import AdditiveSource,RuntimeRegistry,Publications,UnifiedHost
from capability_adapters import DemoAdapters
from carton_tool import register as register_carton

def demo():
    root = Path(__file__).parent
    samples = root/"unified_scenes"
    with TemporaryDirectory() as folder:
        directory = Path(folder)
        for name in ("00_query.json","01_routing.json","02_reservation.json"):
            (directory/name).write_bytes((samples/name).read_bytes())
        runtime = RuntimeRegistry()
        adapters = DemoAdapters(runtime)
        grants = {"analyst":frozenset({"library.query","document.routing"}),
                  "alice":frozenset({"device.reservation","carton.convert"})}
        try:
            host = UnifiedHost(runtime,Publications(directory,root,runtime,
                additive_sources={"library.query.read":AdditiveSource("query_graph_v3.json","library.query")}),grants)
            def request(nonce,actor,alias,payload):
                qid=host.begin(actor,nonce,alias,payload)
                return host.execute_request(actor,qid)
            for nonce,actor,alias,payload in [
                ("Q","analyst","月度借阅查询",{"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}),
                ("D","analyst","单据类别建议",{"lines":[{"field":"description","text":"Power adapter"}]}),
                ("R","alice","设备预约",{"slot":"09:00"}),
                ("C0","alice","纸箱数量换算",{"cartons":3}),
            ]:
                print(request(nonce,actor,alias,payload))
            print("new scene before:",request("N0","analyst","北馆归还核对",
                {"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}))
            (directory/"10_north_returns.json").write_bytes(
                (root/"published_scenes"/"10_north_returns.json").read_bytes())
            print("additive scene:",request("N1","analyst","北馆归还核对",
                {"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}))
            (directory/"03_carton.json").write_bytes((samples/"03_carton.json").read_bytes())
            print("published, no runtime binding:",request("C1","alice","纸箱数量换算",{"cartons":3}))
            register_carton(runtime) # independent tool registration, not a host change
            print("registered:",request("C2","alice","纸箱数量换算",{"cartons":3}))
            print("original:",request("Q2","analyst","月度借阅查询",
                {"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}))
        finally:
            if "host" in locals():
                host.requests.close()
            adapters.close()

if __name__=="__main__":
    demo()
