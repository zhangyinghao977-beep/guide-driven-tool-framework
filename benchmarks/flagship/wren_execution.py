"""Optional Wren-backed read-only physical executor for the flagship expansion.

The ordinary Query Tool still builds and independently verifies the authorized
closed SQL artifact. Wren plans an MDL refSql model over precisely that artifact.
An independent, deliberately tiny SQLGlot wrapper verifier requires every layer
to be a transparent projection of the one scalar result, and the inner AST to
match the authorized SQL exactly. No arbitrary Wren SQL equivalence is claimed.
"""
from dataclasses import replace
import base64
import json
from pathlib import Path
import sys

PROTOTYPE=Path(__file__).resolve().parents[2]/"prototype"
if str(PROTOTYPE) not in sys.path:
    sys.path.insert(0,str(PROTOTYPE))
from capability_adapters import query_capability


class WrenArtifactRejected(ValueError):
    pass


def _nonempty_args(node):
    return {key for key,val in node.args.items() if val is not None and val is not False and val!=[]}


def verify_transformed_sql(approved_sql,transformed_sql,params):
    """Require exact inner AST and only identity projections around it.

    This is an intentionally closed proof relation, not a general SQL
    equivalence or security parser. Reject all unsupported transformations.
    The canonical inner artifact was already independently verified by
    QueryService at the actual permission boundary.
    """
    import sqlglot
    from sqlglot import exp
    try:
        canonical=sqlglot.parse(approved_sql,read="duckdb")
        actual=sqlglot.parse(transformed_sql,read="duckdb")
        if len(canonical)!=1 or len(actual)!=1:
            raise WrenArtifactRejected("expected one statement")
        inner=canonical[0]
        current=actual[0]
        if not isinstance(inner,exp.Select) or len(inner.expressions)!=1 or inner.expressions[0].alias!="value":
            raise WrenArtifactRejected("only one approved scalar value is supported")
        if len(list(inner.find_all(exp.Placeholder)))!=len(params):
            raise WrenArtifactRejected("parameter count does not match approved query")
        if len(list(current.find_all(exp.Placeholder)))!=len(params):
            raise WrenArtifactRejected("parameter count changed")
        depth=0
        while current!=inner:
            depth+=1
            if depth>8 or not isinstance(current,exp.Select) or _nonempty_args(current)!={"expressions","from_"}:
                raise WrenArtifactRejected("not a transparent scalar projection")
            if len(current.expressions)!=1:
                raise WrenArtifactRejected("projection changed")
            projection=current.expressions[0]
            if isinstance(projection,exp.Alias):
                if _nonempty_args(projection)!={"this","alias"} or projection.alias!="value":
                    raise WrenArtifactRejected("result alias changed")
                projection=projection.this
            if not isinstance(projection,exp.Column) or projection.name!="value" or _nonempty_args(projection)-{"this","table"}:
                raise WrenArtifactRejected("outer value changed")
            source=current.args["from_"]
            if not isinstance(source,exp.From) or _nonempty_args(source)!={"this"}:
                raise WrenArtifactRejected("outer source changed")
            sub=source.this
            if not isinstance(sub,exp.Subquery) or _nonempty_args(sub)!={"this","alias"} or not sub.alias:
                raise WrenArtifactRejected("outer source is not the expected subquery")
            alias=sub.args["alias"]
            if not isinstance(alias,exp.TableAlias) or _nonempty_args(alias)!={"this"}:
                raise WrenArtifactRejected("column aliases or other subquery modifiers are unsupported")
            if projection.table not in ("",sub.alias):
                raise WrenArtifactRejected("outer qualification changed")
            current=sub.this
        if depth==0:
            # The Wren refSql model should visibly wrap the approved SQL.
            # Do not silently count returning the untouched input as a Wren plan.
            raise WrenArtifactRejected("no Wren projection to verify")
        return depth
    except WrenArtifactRejected:
        raise
    except Exception as exc:
        raise WrenArtifactRejected("unrecognized artifact") from exc


def transform(approved_sql):
    from wren_core import SessionContext
    mdl={"catalog":"wren","schema":"public","dataSource":"DUCKDB",
         "models":[{"name":"authorized_read","refSql":approved_sql,
                    "columns":[{"name":"value","type":"BIGINT","isCalculated":False}]}],
         "relationships":[],"views":[]}
    context=SessionContext(base64.b64encode(json.dumps(mdl).encode()).decode(),data_source="DUCKDB")
    return context.transform_sql("SELECT value FROM authorized_read")


class VerifiedWrenConnection:
    """One request scope; use Wren planning but never execute unverified output."""
    def __init__(self,db,planner=transform):
        self.db=db
        self.planner=planner
        self.events=[]
    def execute(self,sql,params):
        frozen=tuple(params)
        event={"backend":"wren-refsql","approved_sql":sql,"actual_sql":None,
               "verified":False,"database_called":False}
        self.events.append(event)
        try:
            planned=self.planner(sql)
            if not isinstance(planned,str):
                raise WrenArtifactRejected("invalid planner response")
            depth=verify_transformed_sql(sql,planned,frozen)
            event.update(actual_sql=planned,verified=True,transparent_layers=depth,parameter_count=len(frozen))
        except Exception as exc:
            # Do not report potentially unsafe emitted SQL as a successfully
            # executed statement. No native fallback; fail before DB access.
            event["reason"]="WREN_ARTIFACT_REJECTED"
            raise WrenArtifactRejected("Wren transformation failed independent proof") from exc
        event["database_called"]=True
        return self.db.execute(planned,frozen)


def wren_query_capability(dependencies,planner=transform):
    """Registered adapter; reuse actual query Guide bindings, not a second tool."""
    base_cap=query_capability(dependencies)
    def open_session(qid,actor,request,scene,graph):
        context=dependencies()
        if context is None:
            raise PermissionError("missing trusted query context")
        db,grants=context
        connection=VerifiedWrenConnection(db,planner)
        actual=query_capability(lambda:(connection,grants))
        session=actual.open_session(qid,actor,request,scene,graph)
        def finish(receipt):
            reply,audit=session.finish(receipt)
            # QueryService retains its own compiled SQL/scope-check receipts;
            # this records the actual transformed artifact without saving rows.
            audit={**audit,"backend":"wren-refsql","execution_artifacts":connection.events}
            if connection.events and not connection.events[-1]["verified"]:
                reply={**reply,"reason":"WREN_ARTIFACT_REJECTED"}
            return reply,audit
        return replace(session,finish=finish)
    return replace(base_cap,open_session=open_session)
