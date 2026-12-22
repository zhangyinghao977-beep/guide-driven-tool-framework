"""Independent fourth ability; no import or name in the generic host."""
from framework import Step
from unified_host import Capability,Session

TOOL_ID = "tool.carton.convert"

def register(runtime):
    def validate(scene,graph):
        rule = graph.node(scene["context"]["conversion"],"conversion")
        if not isinstance(rule["items_per_carton"],int) or isinstance(rule["items_per_carton"],bool) or rule["items_per_carton"]<=0:
            raise ValueError("invalid conversion rule")
    def open_session(qid,actor,request,scene,graph):
        output = {}
        rule = graph.node(scene["context"]["conversion"],"conversion")
        def convert(c):
            cartons = c["request"].get("cartons")
            if type(cartons) is not int or cartons<0:
                return Step("invalid")
            output["items"] = cartons * rule["items_per_carton"]
            return Step("done")
        def finish(receipt):
            status,action = receipt.status,receipt.next_action
            if status=="CONFIRMED" and "items" not in output:
                status,action = "GUIDE_EXCEPTION","manual_review"
            result = {"question_id":qid,"status":status,"next_action":action}
            if status=="CONFIRMED":
                result.update(output)
            return result,{}
        return Session(dict(request),{TOOL_ID:convert},finish)
    runtime.register("carton.convert",Capability(frozenset({TOOL_ID}),open_session,validate))
