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


SCENE_PATCH_FIELDS = {"base_release", "scene_id", "aliases", "scenario",
                      "capability", "objects", "edges"}


def merge_scene_patches(base, manifests, allowed_capabilities):
    """Compose one trusted base with additive scene-local knowledge.

    A published delta may refer to existing objects but cannot replace them or
    add outgoing relations to them. This is the legacy scene-input contract,
    not a registry of executable capabilities or caller access.
    """
    from copy import deepcopy

    raw = deepcopy(base)
    scenes = {}
    scenarios = set()
    for m in manifests:
        if not isinstance(m, dict) or set(m) != SCENE_PATCH_FIELDS or m["base_release"] != base["release"]:
            raise ValueError("unknown manifest schema or base version")
        if (not isinstance(m["scene_id"], str) or not m["scene_id"] or m["scene_id"] in scenes
                or not isinstance(m["aliases"], list) or not m["aliases"]
                or any(not isinstance(a, str) or not a for a in m["aliases"])
                or len(m["aliases"]) != len(set(m["aliases"]))
                or not isinstance(m["scenario"], str) or not m["scenario"] or m["scenario"] in scenarios):
            raise ValueError("invalid or duplicate scene or alias")
        if m["capability"] not in allowed_capabilities:
            raise ValueError("unregistered executable capability")
        objects, edges = m["objects"], m["edges"]
        if not isinstance(objects, dict) or not isinstance(edges, list):
            raise ValueError("invalid additive objects or edges")
        if set(objects) & set(raw["objects"]):
            raise ValueError("additive manifest cannot overwrite existing knowledge")
        if any(e["from"] not in objects for e in edges):
            raise ValueError("manifest cannot amend existing object's relations")
        raw["objects"].update(deepcopy(objects))
        raw["edges"].extend(deepcopy(edges))
        scenarios.add(m["scenario"])
        scenes[m["scene_id"]] = m
    snapshot = json.dumps({"base": base, "manifests": manifests}, sort_keys=True, ensure_ascii=False)
    fingerprint = hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
    raw["release"] += "+" + fingerprint[:16]
    return raw, scenes, fingerprint
