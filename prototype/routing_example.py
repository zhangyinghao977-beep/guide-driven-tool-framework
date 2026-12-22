"""Text-to-category extension. Inputs are synthetic extracted lines, not OCR."""
import copy
import json
import re
from pathlib import Path
from graph_query import Graph
from framework import MainGuide, Step

def load_routing_graph():
    data = json.loads(Path(__file__).with_name("routing_knowledge.json").read_text(encoding="utf-8"))
    return Graph(data, relation_types={"supports_category": ("phrase", "category")})

def evidence_for(lines, graph):
    candidates = {}
    for index, line in enumerate(lines):
        field, text = line.get("field"), line.get("text")
        if not isinstance(text, str):
            continue
        for id_, node in graph.objects.items():
            if node["kind"] != "phrase" or field not in node["allowed_fields"]:
                continue
            if node["match"] != "whole_phrase_within_one_field":
                raise ValueError("unsupported matching contract")
            for phrase in node["aliases"]:
                pattern = r"(?<!\w)" + r"\s+".join(re.escape(w) for w in phrase.split()) + r"(?!\w)"
                for match in re.finditer(pattern, text, flags=re.IGNORECASE):
                    cat = graph.one(id_, "supports_category")
                    candidates.setdefault(cat, []).append({"line": index, "field": field, "phrase": id_,
                                                            "span": [match.start(), match.end()]})
    return candidates

class RoutingService:
    def __init__(self, graph, proposer=None):
        self.graph = graph
        self.proposer = proposer or (lambda confirmed: confirmed)
    def route(self, question_id, lines):
        bindings, finish = self.bind_route(question_id)
        receipt = MainGuide(self.graph.build_guide("guide.routing.main", bindings)).run(question_id, {"lines": lines})
        return finish(receipt)

    def bind_route(self, question_id):
        # Inputs in this demonstration are fixture text only.
        confirmed_category = {}
        def prepare(c):
            return Step("ready", {"candidates": evidence_for(c["request"]["lines"], self.graph)})
        def inspect(c):
            candidates = c["candidates"]
            if len(candidates) != 1:
                return Step("review")
            category, evidence = next(iter(candidates.items()))
            return Step("unique", {"confirmed": {"category": category, "evidence": evidence}})
        def propose(c):
            return Step("proposed", {"proposal": self.proposer(copy.deepcopy(c["confirmed"]))})
        def verify(c):
            fresh = evidence_for(c["request"]["lines"], self.graph)
            confirmed = c["confirmed"]
            if (len(fresh) != 1 or fresh.get(confirmed["category"]) != confirmed["evidence"] or
                    c["proposal"] != confirmed):
                return Step("review")
            confirmed_category.update(copy.deepcopy(confirmed))
            return Step("confirmed")
        bindings = {"tool.routing.prepare": prepare, "tool.routing.inspect": inspect,
                    "tool.routing.propose": propose, "tool.routing.verify": verify}
        def finish(receipt):
            status = receipt.status
            next_action = receipt.next_action
            if status == "SUGGESTED" and not confirmed_category:
                status, next_action = "GUIDE_EXCEPTION", "manual_review"
            out = {"question_id": question_id, "status": status, "next_action": next_action}
            if status == "SUGGESTED":
                out.update(confirmed_category)
            return out
        return bindings, finish

if __name__ == "__main__":
    graph = load_routing_graph()
    service = RoutingService(graph)
    for q, lines in [
        ("R1",[{"field":"item_name","text":"Laptop charger"},{"field":"description","text":"Power adapter"}]),
        ("R2",[{"field":"description","text":"Book repair"}]),
        ("R3",[{"field":"item_name","text":"Laptop"},{"field":"description","text":"charger"}]),
        ("R4",[{"field":"item_name","text":"Device repair"},{"field":"description","text":"Book repair"}])
    ]:
        print(json.dumps(service.route(q, lines), ensure_ascii=False))
