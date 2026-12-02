"""Rewrites a JSON schema so it satisfies OpenAI/Azure strict mode."""
import copy


def make_strict(schema: dict) -> dict:
    schema = copy.deepcopy(schema)
    _make_strict_in_place(schema)
    return schema


def _make_strict_in_place(node) -> None:
    if isinstance(node, dict):
        node_type = node.get("type")
        is_object = node_type == "object" or (isinstance(node_type, list) and "object" in node_type)
        props = node.get("properties")
        if is_object and props:
            node["additionalProperties"] = False
            node["required"] = list(props.keys())
        for value in node.values():
            _make_strict_in_place(value)
    elif isinstance(node, list):
        for item in node:
            _make_strict_in_place(item)
