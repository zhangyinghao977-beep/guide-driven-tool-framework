"""Trusted, independently registered adapters for the existing synthetic domains."""
import sqlite3
from unified_host import Capability, Session
from framework import Step
from graph_query import QueryService, client_order
from knowledge_graph import JoinFieldConflict
from query_extensions import EXT_GRANTS, fixture
from routing_example import RoutingService
from registered_reservation import reservation_bindings
from reservation import ReservationSubGuide, Rules, DispatchTimeout

QUERY_IDS = frozenset({"tool.prepare","tool.inspect","tool.access","tool.plan","tool.verify","tool.execute"})
ROUTING_IDS = frozenset({"tool.routing.prepare","tool.routing.inspect","tool.routing.propose","tool.routing.verify"})
RESERVATION_IDS = frozenset({"tool.reservation.prepare","tool.reservation.propose","tool.reservation.inspect",
                             "tool.reservation.execute","tool.reservation.receipt","tool.reservation.cleanup","tool.reservation.readback"})

def validate_query_scene(scene, graph):
    scenario = scene["context"]["scenario"]
    graph.node(scenario, "scenario")
    if graph.one(scenario, "entry_guide") != scene["guide"]:
        raise ValueError("query guide differs from registered scenario")
    metrics = graph.related(scenario, "allows_metric")
    dimensions = graph.related(scenario, "allows_dimension")
    if not metrics or not dimensions:
        raise ValueError("scene has no declared query scope")
    for metric in metrics:
        for dimension in dimensions:
            try:
                graph.requirements(metric, dimension, scenario=scenario)
            except JoinFieldConflict:
                # A declared candidate may be intentionally incompatible with
                # another candidate. Publish knowledge of the conflict, not
                # permission to execute that combination. Inspect reports it
                # against the actual request; malformed declarations still fail.
                pass


def query_capability(dependencies):
    """One installed query adapter, bound to trusted execution dependencies."""
    def open_query(qid, actor, request, scene, graph):
        context = dependencies()
        if context is None:
            raise PermissionError("missing trusted query context")
        db, grants = context
        scenario = scene["context"]["scenario"]
        if actor not in grants:
            raise PermissionError("actor not authorized")
        order = client_order(qid,request,graph,scenario)
        service = QueryService(db,graph,grants=grants,allowed_scenarios={scenario})
        bindings, finish = service.bind_query(qid,order,actor,scenario)
        def wrap(receipt):
            reply = finish(receipt)
            return reply,service.audit[-1]
        return Session(dict(request),bindings,wrap)
    return Capability(QUERY_IDS,open_query,validate_query_scene)


class DemoAdapters:
    def __init__(self, runtime, query_grants=None):
        self.query_db = fixture()
        self.query_grants = EXT_GRANTS if query_grants is None else query_grants
        self.reservation_db = sqlite3.connect(":memory:")
        self.reservation_fault = None  # synthetic fault injection only
        self.reservation_rules = Rules("v1",frozenset({"alice"}),frozenset({"09:00","10:00"}))

        def validate_routing(scene, graph):
            if scene["guide"] != "guide.routing.main" or scene["context"]:
                raise ValueError("unsupported routing contract")

        def open_routing(qid, actor, request, scene, graph):
            service = RoutingService(graph)
            bindings,finish = service.bind_route(qid)
            return Session({"lines":request["lines"]},bindings,lambda receipt:(finish(receipt),{}))

        def validate_reservation(scene, graph):
            if (scene["guide"] != "guide.reservation.main" or scene["context"]
                    or scene.get("recovery_guide") not in (None,"guide.reservation.reconcile")):
                raise ValueError("unsupported reservation contract")

        def open_reservation(qid, actor, request, scene, graph):
            # Authenticated actor in this toy is supplied independently of the proposal.
            req = {"actor":actor,"slot":request.get("slot")}
            sub = ReservationSubGuide(self.reservation_rules,self.reservation_db,fault=self.reservation_fault)
            bindings = reservation_bindings(sub)
            execute,check = bindings["tool.reservation.execute"],bindings["tool.reservation.receipt"]
            observed = {"confirmed":False}
            def guarded_execute(c):
                if sub.inspect(c).outcome != "accepted":
                    raise PermissionError("execution boundary rejected proposal")
                return execute(c)
            def guarded_check(c):
                reply = check(c)
                observed["confirmed"] = reply.outcome=="confirmed"
                return reply
            bindings["tool.reservation.execute"] = guarded_execute
            bindings["tool.reservation.receipt"] = guarded_check
            def finish(receipt):
                status,action = receipt.status,receipt.next_action
                if status == "CONFIRMED" and not observed["confirmed"]:
                    status,action = "GUIDE_EXCEPTION","manual_review"
                return {"question_id":qid,"status":status,"next_action":action},{"cleanup_count":sub.cleaned}
            return Session(req,bindings,finish,{"DispatchTimeout":DispatchTimeout})

        def reconcile_reservation(qid,actor,request,scene,graph):
            sub=ReservationSubGuide(self.reservation_rules,self.reservation_db)
            observed={"confirmed":False}
            def readback(c):
                outcome=sub.readback(c["operation_id"],actor,c["request"].get("slot"))
                observed["confirmed"]=outcome=="CONFIRMED"
                return Step(outcome.lower())
            def finish(receipt):
                status,action=receipt.status,receipt.next_action
                if status=="CONFIRMED" and not observed["confirmed"]:
                    status,action="UNKNOWN","reconcile_or_handoff"
                return {"question_id":qid,"status":status,"next_action":action},{}
            return Session({"slot":request.get("slot")},{"tool.reservation.readback":readback},finish,
                           {"DispatchTimeout":DispatchTimeout})

        runtime.register("library.query",query_capability(lambda: (self.query_db,self.query_grants)))
        runtime.register("document.routing",Capability(ROUTING_IDS,open_routing,validate_routing,
                         relation_types={"supports_category":("phrase","category")}))
        runtime.register("device.reservation",Capability(RESERVATION_IDS,open_reservation,validate_reservation,
                         exceptions={"DispatchTimeout":DispatchTimeout},open_recovery_session=reconcile_reservation))

    def close(self):
        self.query_db.close()
        self.reservation_db.close()
