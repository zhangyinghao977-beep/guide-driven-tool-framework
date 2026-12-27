"""Derived symbolic posting graphs; authoritative facts remain in Graph.

All masks use the same release-local object universe. This is a retrieval
constraint, not an access grant. Never expose internal candidate masks to callers.
"""
from collections import defaultdict
from dataclasses import dataclass
from types import MappingProxyType

class UnknownConstraint(ValueError):
    """Unregistered or malformed expression, never treated as an empty set."""

@dataclass(frozen=True)
class MaskConstraints:
    """Conjoin explicit permissions and obligations in one finite universe.

    None is an omitted allow constraint; zero is an explicitly empty allow.
    The mask is a representation of a set, not an execution grant.
    """
    universe: int
    allowed: int
    required: int = 0
    denied: int = 0

    def __post_init__(self):
        if type(self.universe) is not int or self.universe < 0:
            raise ValueError("invalid constraint universe")
        for mask in (self.allowed, self.required, self.denied):
            self._validate(mask)

    def _validate(self, mask):
        if type(mask) is not int or mask < 0 or mask & ~self.universe:
            raise ValueError("constraint outside reference universe")

    @classmethod
    def unrestricted(cls, universe):
        return cls(universe, universe)

    def conjoin(self, allow=None, require=0, deny=0):
        if allow is not None:
            self._validate(allow)
        self._validate(require)
        self._validate(deny)
        return MaskConstraints(self.universe,
                               self.allowed if allow is None else self.allowed & allow,
                               self.required | require, self.denied | deny)

    @property
    def feasible(self):
        return self.allowed & (self.universe & ~self.denied)

    def accepts(self, actual):
        self._validate(actual)
        return not ((self.required & ~self.feasible) |
                    (actual & ~self.feasible) | (self.required & ~actual))


class BitmapGraph:
    def __init__(self, graph):
        self.release = graph.release
        self.ids = tuple(sorted(graph.objects))
        self.positions = MappingProxyType({k:i for i,k in enumerate(self.ids)})
        posts = defaultdict(int)
        owners = {}
        for key, node in graph.objects.items():
            kind = node["kind"]
            bit = self.mask((key,))
            posts["kind", kind] |= bit
            for alias in node.get("aliases", ()):
                posts["alias", kind, alias] |= bit
            if kind == "field":
                owner = graph.one(key, "belongs_to")
                owners[key] = self.mask((owner,))
                for symbol in {node["physical"], *node.get("aliases", ()), *node.get("symbols", ())}:
                    if not isinstance(symbol,str) or not symbol:
                        raise ValueError("invalid registered field symbol")
                    posts["has_symbol", symbol] |= owners[key]
            if kind == "scenario":
                for k in ("metric","dimension"):
                    posts["allows",key,k] = self.mask(graph.related(key,"allows_"+k))
        self.postings = MappingProxyType(dict(posts))
        self.field_owners = MappingProxyType(owners)

    def mask(self, ids):
        value = 0
        for id_ in ids:
            value |= 1 << self.positions[id_]
        return value

    def decode(self, value):
        if value < 0 or value.bit_length() > len(self.ids):
            raise ValueError("mask outside registered object universe")
        out = []
        if value.bit_count() <= 64:
            while value:
                low = value & -value
                out.append(self.ids[low.bit_length()-1])
                value ^= low
        else:
            # Avoid repeatedly copying a large integer while materializing a
            # dense projection. Sparse selections use the path above.
            for i, byte in enumerate(value.to_bytes((value.bit_length()+7)//8,"little")):
                while byte:
                    low=byte & -byte
                    out.append(self.ids[8*i+low.bit_length()-1])
                    byte ^= low
        return tuple(out)

    def match(self, kind, alias, scenario):
        return self.postings.get(("alias",kind,alias),0) & self.postings.get(("allows",scenario,kind),0)

    def owners(self, fields):
        result = 0
        for field in fields:
            result |= self.field_owners[field]
        return result

    def table_mask(self, expr, scope):
        universe = scope & self.postings.get(("kind","table"),0)
        if scope != universe:
            raise ValueError("table scope contains a non-table")
        def eval_(node):
            if not isinstance(node,dict):
                raise UnknownConstraint("constraint must be an object")
            if set(node)=={"symbol"}:
                symbol=node["symbol"]
                key=("has_symbol",symbol)
                if not isinstance(symbol,str) or key not in self.postings:
                    raise UnknownConstraint("unregistered field symbol")
                return universe & self.postings[key]
            if set(node)=={"op","arg"} and node["op"]=="not":
                return universe & ~eval_(node["arg"])
            if set(node)=={"op","args"} and node["op"] in ("and","or"):
                args=node["args"]
                if not isinstance(args,list) or not args:
                    raise UnknownConstraint("empty or malformed conjunction/disjunction")
                # Evaluate every child even after a zero result: unknown != empty.
                masks=[eval_(arg) for arg in args]
                result=universe if node["op"]=="and" else 0
                for mask in masks:
                    result=(result & mask) if node["op"]=="and" else (result | mask)
                return result
            raise UnknownConstraint("unregistered expression")
        return eval_(expr)

    def table_candidates(self, expr, scope_ids):
        return self.decode(self.table_mask(expr,self.mask(scope_ids)))

