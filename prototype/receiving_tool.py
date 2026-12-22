"""Read-only receiving intake: compose existing category and carton Tools."""
from framework import Step
from unified_host import Capability, Session

TOOL_IDS=frozenset({"tool.receiving.prepare","tool.receiving.classify","tool.receiving.count","tool.receiving.inspect"})
CONTEXT={"routing_scene":"routing","carton_scene":"carton"}

def register(runtime,get_host):
    def validate(scene,graph):
        if scene["context"]!=CONTEXT or scene["guide"]!="guide.receiving.main":
            raise ValueError("unsupported receiving contract")
    def open_session(qid,actor,request,scene,graph):
        host=get_host()
        snapshot=host.publications.fingerprint
        results={}
        child_ids=[]
        def prepare(c):
            req=c["request"]
            lines=req.get("lines")
            if (not isinstance(lines,list) or not lines or any(not isinstance(x,dict) for x in lines)
                or any(type(req.get(k)) is not int or req[k]<0 for k in ("cartons","declared_items"))):
                return Step("clarify")
            return Step("ready")
        def child(suffix,scene_id,cap,payload):
            child_id=qid+":"+suffix
            child_ids.append(child_id)
            return host.dispatch_pinned(child_id,actor,scene_id,cap,snapshot,payload)
        def classify(c):
            out=child("routing",scene["context"]["routing_scene"],"document.routing",{"lines":c["request"]["lines"]})
            if out.get("next_action")=="refresh_knowledge":
                return Step("stale")
            if out["status"]!="SUGGESTED" or not isinstance(out.get("category"),str) or not out.get("evidence"):
                return Step("review")
            return Step("classified",{"category":out["category"]})
        def count(c):
            out=child("carton",scene["context"]["carton_scene"],"carton.convert",{"cartons":c["request"]["cartons"]})
            if out.get("next_action")=="refresh_knowledge":
                return Step("stale")
            if out["status"]!="CONFIRMED" or type(out.get("items")) is not int:
                return Step("review")
            return Step("counted",{"computed_items":out["items"]})
        def inspect(c):
            if host.publications.fingerprint!=snapshot:
                return Step("stale")
            if c["computed_items"]!=c["request"]["declared_items"]:
                return Step("mismatch")
            results.update(category=c["category"],verified_items=c["computed_items"])
            return Step("ready")
        def finish(receipt):
            status,action=receipt.status,receipt.next_action
            if status=="READY_FOR_RECEIVING_REVIEW" and not results:
                status,action="GUIDE_EXCEPTION","manual_review"
            reply={"question_id":qid,"status":status,"next_action":action}
            if status=="READY_FOR_RECEIVING_REVIEW":
                reply.update(results)
            return reply,{"child_question_ids":tuple(child_ids),"pinned_snapshot":snapshot}
        return Session(dict(request),dict(zip(("tool.receiving.prepare","tool.receiving.classify",
                           "tool.receiving.count","tool.receiving.inspect"),(prepare,classify,count,inspect))),finish)
    runtime.register("receiving.review",Capability(TOOL_IDS,open_session,validate))

