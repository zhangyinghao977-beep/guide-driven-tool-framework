"""One registered read-only expansion; no separate knowledge store or dispatcher.

The input is synthetic extracted monthly reconciliation material, not real OCR.
Company/action meaning stays in the fixture/catalog. Each exact scope has an
independently granted internal child scene using the existing Query Tool.
"""
from collections.abc import Mapping
from dataclasses import replace
from datetime import date
import math
from pathlib import Path
import copy
import json
import sqlite3

from framework import Step
from graph_query import Grant
from knowledge_catalog import load_catalog
from capability_adapters import query_capability
from unified_host import Capability, Session

ROOT=Path(__file__).parent
SOURCE=load_catalog(ROOT/"expense_recon_knowledge.json")
RELATION_TYPES={"expense_alias_scope":("expense_alias","expense_scope"),
                "expense_alias_metric":("expense_alias","metric")}
SCOPE_IDS=tuple(sorted(k for k,v in SOURCE["objects"].items() if v["kind"]=="expense_scope"))
TOOL_IDS=frozenset("tool.expense."+name for name in ("scope","extract","resolve","query"))
PARENT="expense.review"
PARENT_SCENE="expense_review"


def catalog(domain):
    raw=copy.deepcopy(SOURCE)
    raw["release"]=f"expense-recon-{domain}"
    for name in ("invoice","attachment","approval"):
        raw["objects"][f"table.expense.{name}"]["physical"]=f"expense_{name}_{domain:04d}"
    return raw


def populate(db,domain):
    invoice,attachment,approval=(f"expense_{name}_{domain:04d}" for name in ("invoice","attachment","approval"))
    db.execute(f"CREATE TABLE {invoice}(invoice_id INTEGER PRIMARY KEY,amount INTEGER NOT NULL,company TEXT NOT NULL,month TEXT NOT NULL,status TEXT NOT NULL)")
    db.execute(f"CREATE TABLE {attachment}(id INTEGER PRIMARY KEY,invoice_id INTEGER NOT NULL,tag TEXT NOT NULL)")
    db.execute(f"CREATE TABLE {approval}(id INTEGER PRIMARY KEY,invoice_id INTEGER NOT NULL,state TEXT NOT NULL)")
    # A Jan and Feb have equal verified row counts but different amounts.
    # Each of the two Jan qualified A invoices has three matching attachments.
    rows=[(1,100+domain,"A","2026-01","paid"),(2,59+domain,"A","2026-01","paid"),
          (3,61+domain,"A","2026-02","paid"),(4,37+domain,"A","2026-02","paid"),
          (5,400,"A","2026-01","paid"),(6,700,"A","2026-01","draft"),
          (7,70+domain,"B","2026-01","paid"),(8,20+domain,"B","2026-01","paid"),
          (9,800,"B","2026-01","paid"),(10,900,"B","2026-01","draft")]
    db.executemany(f"INSERT INTO {invoice} VALUES (?,?,?,?,?)",rows)
    # Invoice 5 has attachments but approval rejected; 9 has approval but no qualifying attachment.
    att=[(i,"receipt") for i in (1,2,3,4,7,8) for _ in range(3)]
    att.extend([(5,"receipt"),(6,"receipt"),(9,"misc"),(10,"receipt")])
    app=[(i,"accepted") for i in range(1,11) if i!=5]+[(5,"rejected")]
    db.executemany(f"INSERT INTO {attachment}(invoice_id,tag) VALUES (?,?)",att)
    db.executemany(f"INSERT INTO {approval}(invoice_id,state) VALUES (?,?)",app)
    return len(rows)+len(att)+len(app)


def create_db(domain=0):
    db=sqlite3.connect(":memory:")
    populate(db,domain);db.commit();db.execute("PRAGMA query_only=ON")
    return db


def manifest(scope=None,filename="expense_recon_knowledge.json",release=SOURCE["release"]):
    if scope is None:
        return {"scene_id":PARENT_SCENE,"aliases":["多公司发票核对"],"capability":PARENT,
                "catalog":filename,"release":release,"guide":"guide.expense.main","context":{}}
    spec=SOURCE["objects"][scope]
    return {"scene_id":spec["scene"],"aliases":[spec["scene"]],"capability":spec["capability"],
            "catalog":filename,"release":release,"guide":"guide.query.main",
            "context":{"scenario":spec["scenario"]},"visibility":"internal"}


def request(company,action,month="2026-01",amount=159,term="有效金额"):
    return {"scope":{"company":company,"action":action},"term":term,
            "material":{"company":company,"month":month,"amount":amount,"confidence":0.98,"stamped_blur":False}}


def registered_scope(graph,key):
    spec=graph.node(key,"expense_scope")
    if spec!=SOURCE["objects"][key]:
        raise ValueError("scope differs from independently installed capability binding")
    return spec


def child_matches(scene,spec):
    return (scene["scene_id"]==spec["scene"] and scene["capability"]==spec["capability"]
            and scene["guide"]=="guide.query.main" and scene["context"]=={"scenario":spec["scenario"]}
            and scene.get("visibility")=="internal")


class ScopedQueryGrants(Mapping):
    """Read the existing trusted grants at QueryService's formal check.

    The exact capability ID is one scope coordinate. No independent unions of
    company/action permissions, and no company/action fields in the Host.
    """
    def __init__(self,get_host,spec,metric,fields,overrides):
        self.get_host,self.spec,self.metric,self.fields,self.overrides=get_host,spec,metric,fields,overrides
    def __iter__(self):
        return iter(self.get_host().capability_grants)
    def __len__(self):
        return len(self.get_host().capability_grants)
    def __getitem__(self,actor):
        if self.spec["capability"] not in self.get_host().capability_grants.get(actor,frozenset()):
            raise KeyError(actor)
        # The optional trusted fixture can independently deny fields. It cannot
        # expand the registered company or metric scope.
        banned=frozenset(self.overrides.get((actor,self.spec["capability"]),()))
        return Grant(self.fields,(self.spec["company"],),self.metric,
                     frozenset({"dimension.expense.total"}),banned)


def register(runtime,db,get_host,overrides=None,*,query_factory=query_capability):
    overrides={} if overrides is None else overrides
    fields=frozenset(k for k,v in SOURCE["objects"].items() if k.startswith("field.expense.") and v["kind"]=="field")
    for key in SCOPE_IDS:
        spec=SOURCE["objects"][key]
        metric=frozenset(edge["to"] for edge in SOURCE["edges"]
                         if edge["from"]==spec["scenario"] and edge["relation"]=="allows_metric")
        grants=ScopedQueryGrants(get_host,spec,metric,fields,overrides)
        capability=query_factory(lambda grants=grants:(db,grants))
        def validate(scene,graph,key=key,prior=capability.validate_scene,metric=metric):
            current=registered_scope(graph,key)
            if not child_matches(scene,current) or frozenset(graph.related(current["scenario"],"allows_metric"))!=metric:
                raise ValueError("internal query scope differs from installed contract")
            prior(scene,graph)
        runtime.register(spec["capability"],replace(capability,validate_scene=validate,relation_types=RELATION_TYPES))

    def validate_parent(scene,graph):
        if scene["scene_id"]!=PARENT_SCENE or scene["guide"]!="guide.expense.main" or scene["context"] or scene.get("visibility","public")!="public":
            raise ValueError("invalid expense parent")
        coordinates=set()
        for key in SCOPE_IDS:
            spec=registered_scope(graph,key)
            pair=(spec["company"],spec["action"])
            if pair in coordinates:raise ValueError("duplicate expense scope")
            coordinates.add(pair)
        for key,obj in graph.objects.items():
            if obj["kind"]=="expense_alias":
                scope=registered_scope(graph,graph.one(key,"expense_alias_scope"))
                if graph.one(key,"expense_alias_metric") not in graph.related(scope["scenario"],"allows_metric"):
                    raise ValueError("alias points outside registered scope")
                if not obj.get("aliases") or not obj.get("source"):raise ValueError("missing alias declaration")

    def open_review(qid,actor,request,scene,graph):
        host=get_host()
        snapshot=host.publications.fingerprint
        result={}
        audit={"pinned_snapshot":snapshot}
        def visible():
            # Scope projection returns only authorized coordinate labels, not
            # underlying definitions/evidence. Match exact registered address.
            granted=host.capability_grants.get(actor,frozenset())
            return [(key,spec) for key in SCOPE_IDS if (spec:=registered_scope(graph,key))["capability"] in granted]
        def candidates(term,key):
            return {graph.one(alias,"expense_alias_metric") for alias in graph.lookup("expense_alias",term)
                    if graph.one(alias,"expense_alias_scope")==key}
        def scope(c):
            scopes=visible()
            if not scopes:
                result.update(reason="SCOPE_DENIED",visible_scopes=[])
                return Step("denied")
            proposal=c["request"].get("scope")
            if proposal is None:
                term=c["request"].get("term")
                options=set().union(*(candidates(term,k) for k,_ in scopes)) if isinstance(term,str) else set()
                result.update(reason="SCOPED_JARGON_CONFLICT" if len(options)>1 else "SCOPE_REQUIRED",
                              visible_scopes=[{"company":s["company"],"action":s["action"]} for _,s in scopes])
                return Step("clarify")
            if not isinstance(proposal,dict) or set(proposal)!={"company","action"}:
                result["reason"]="INVALID_SCOPE";return Step("denied")
            for key,spec in scopes:
                if proposal=={"company":spec["company"],"action":spec["action"]}:
                    selected=host.publications.active.get(spec["scene"])
                    if (selected is None or not child_matches(selected[0],spec)
                        or selected[0]['catalog']!=scene['catalog'] or host.publications.fingerprint!=snapshot):
                        result["reason"]="STALE_OR_MISSING_SCOPE";return Step("stale")
                    audit["scope_id"]=key
                    return Step("selected",{"scope_id":key})
            result["reason"]="SCOPE_DENIED";return Step("denied")

        def extract(c):
            m=c["request"].get("material")
            spec=registered_scope(graph,c["scope_id"])
            if not isinstance(m,dict):
                result["reason"]="MISSING_MATERIAL";return Step("review")
            if m.get("company")!=spec["company"]:
                result["reason"]="MATERIAL_SCOPE_MISMATCH";return Step("denied")
            confidence=m.get("confidence")
            month=m.get("month")
            amount=m.get("amount")
            if (type(confidence) not in {int,float} or not 0.90<=confidence<=1 or not math.isfinite(confidence)
                or m.get("stamped_blur") is not False or type(amount) is not int or amount<0):
                result["reason"]="REVIEW_EXTRACTED_MATERIAL";return Step("review")
            try:
                if not isinstance(month,str) or date.fromisoformat(month+"-01").strftime("%Y-%m")!=month:
                    raise ValueError("invalid month")
            except (ValueError,TypeError):
                result["reason"]="REVIEW_EXTRACTED_MONTH";return Step("review")
            return Step("extracted",{"extracted":{"company":m["company"],"month":month,"amount":amount}})

        def resolve(c):
            term=c["request"].get("term")
            hits=candidates(term,c["scope_id"]) if isinstance(term,str) else set()
            if len(hits)!=1:
                result["reason"]="SCOPED_JARGON_CONFLICT" if hits else "UNKNOWN_SCOPED_TERM"
                return Step("clarify")
            metric=next(iter(hits))
            return Step("resolved",{"metric_id":metric})

        def query(c):
            spec=registered_scope(graph,c["scope_id"])
            # Recheck the selected coordinate at the actual child dispatch;
            # Prepare's projection is not an authorization receipt.
            if spec["capability"] not in host.capability_grants.get(actor,frozenset()):
                result["reason"]="SCOPE_DENIED";return Step("denied")
            metric=c["metric_id"]
            selected=host.publications.active.get(spec["scene"])
            if (selected is None or not child_matches(selected[0],spec)
                    or selected[0]['catalog']!=scene['catalog'] or selected[1].release!=graph.release):
                result["reason"]="STALE_OR_MISSING_SCOPE";return Step("stale")
            if metric not in graph.related(spec["scenario"],"allows_metric") or c["extracted"]["company"]!=spec["company"]:
                result["reason"]="SCOPE_DENIED";return Step("denied")
            # Only trusted slot outputs are passed to the real registered child.
            payload={"metric_term":graph.node(metric,"metric")["aliases"][0],"metric_choice":metric,
                     "dimension_term":"总计","month":c["extracted"]["month"]}
            out=host.dispatch_pinned(qid,actor,spec["scene"],spec["capability"],snapshot,payload)
            audit.update(child_question_id=out.get("question_id"),child_scene=spec["scene"],child_status=out.get("status"))
            if out.get("next_action")=="refresh_knowledge":
                result["reason"]="STALE_OR_MISSING_SCOPE";return Step("stale")
            if out["status"] in {"DENIED","NOT_AVAILABLE"}:
                result["reason"]="QUERY_DENIED";return Step("denied")
            if out["status"]=="NEEDS_CLARIFICATION":
                result["reason"]="QUERY_CLARIFICATION";return Step("clarify")
            rows=out.get("rows")
            if (out.get("question_id")!=qid or out["status"]!="CONFIRMED" or not isinstance(rows,list)
                    or len(rows)!=1 or set(rows[0])!={"value"} or type(rows[0]["value"]) is not int):
                result["reason"]="QUERY_RECEIPT_UNCONFIRMED";return Step("review")
            result["observed_total"]=rows[0]["value"]
            if result["observed_total"]!=c["extracted"]["amount"]:
                result["reason"]="TOTAL_MISMATCH";return Step("review")
            result["confirmed"]=True
            return Step("confirmed")

        def finish(receipt):
            status,action=receipt.status,receipt.next_action
            if status=="CONFIRMED" and not result.get("confirmed"):
                status,action="GUIDE_EXCEPTION","manual_review"
            reply={"question_id":qid,"status":status,"next_action":action}
            if "reason" in result:reply["reason"]=result["reason"]
            if "visible_scopes" in result:reply["visible_scopes"]=result["visible_scopes"]
            if "observed_total" in result and status in {"CONFIRMED","NEEDS_REVIEW"}:
                reply["observed_total"]=result["observed_total"]
            return reply,audit
        return Session(dict(request),dict(zip(("tool.expense.scope","tool.expense.extract","tool.expense.resolve","tool.expense.query"),
                                             (scope,extract,resolve,query))),finish)
    runtime.register(PARENT,Capability(TOOL_IDS,open_review,validate_parent,relation_types=RELATION_TYPES))


def write_manifests(folder,filename,release):
    folder.mkdir(exist_ok=True)
    for scope in (None,*SCOPE_IDS):
        m=manifest(scope,filename,release)
        (folder/(m["scene_id"]+".json")).write_text(json.dumps(m,ensure_ascii=False))


if __name__=="__main__":
    from tempfile import TemporaryDirectory
    from unified_host import RuntimeRegistry,Publications,UnifiedHost
    with TemporaryDirectory() as directory:
        path=Path(directory);db=create_db();rt=RuntimeRegistry()
        host=None
        register(rt,db,lambda:host)
        write_manifests(path,"expense_recon_knowledge.json",SOURCE["release"])
        host=UnifiedHost(rt,Publications(path,ROOT,rt),{
            "analyst":frozenset({PARENT,"expense.query.a.reconcile","expense.query.b.summary"})})
        try:
            for i,r in enumerate((request("A","reconcile"),request("A","reconcile","2026-02",98),
                request("B","summary",amount=890),request("B","reconcile"),{"term":"有效金额"})):
                q=host.begin("analyst",str(i),"多公司发票核对",r)
                print(host.execute_request("analyst",q))
        finally:
            host.requests.close();db.close()
