"""Load a complete trusted snapshot or a single additive, digest-pinned release.

A release delta is a publisher action, not a business scene manifest. It may
explicitly register new relations from existing objects; it never overwrites
objects or removes existing relations. Scene-local permissions remain separate.
"""
import hashlib
import json
from pathlib import Path


FULL = {"release", "objects", "edges"}
DELTA = FULL | {"base", "base_release", "base_sha256"}


def _read(data):
    value = json.loads(data)
    if not isinstance(value, dict) or not isinstance(value.get("release"), str):
        raise ValueError("invalid catalog identity")
    if not isinstance(value.get("objects"), dict) or not isinstance(value.get("edges"), list):
        raise ValueError("invalid catalog objects or edges")
    return value


def load_catalog(path):
    path = Path(path)
    data = _read(path.read_bytes())
    if set(data) == FULL:
        return data
    if set(data) != DELTA:
        raise ValueError("unknown catalog schema")
    name = data["base"]
    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".json"):
        raise ValueError("base must be a local JSON basename")
    base_path = (path.parent / name).resolve()
    if base_path.parent != path.parent.resolve() or base_path == path.resolve():
        raise ValueError("base outside catalog root or recursive")
    raw = base_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != data["base_sha256"]:
        raise ValueError("base digest mismatch")
    base = _read(raw)
    # Only a single full base; do not silently follow arbitrary chains.
    if set(base) != FULL or base["release"] != data["base_release"] or base["release"] == data["release"]:
        raise ValueError("base release mismatch or nested delta")
    if base["objects"].keys() & data["objects"].keys():
        raise ValueError("release delta cannot overwrite objects")
    edges = base["edges"] + data["edges"]
    edge_keys = {tuple(sorted(edge.items())) for edge in edges}
    if len(edge_keys) != len(edges):
        raise ValueError("duplicate relation registration")
    return {"release": data["release"],
            "objects": {**base["objects"], **data["objects"]},
            "edges": edges}
