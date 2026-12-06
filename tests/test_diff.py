"""Drift classification.

The severity of a change is the whole product, so every rule has a test that
pins the direction - widening safe, narrowing breaking.
"""

from __future__ import annotations

import pytest
from conftest import roundtrip, snapshot, tool

from mcplock.diff import (
    BREAKING,
    NEW,
    RISKY,
    SAFE,
    SEVERITY_RANK,
    diff_snapshots,
)
from mcplock.snapshot import Prompt, Resource


def kinds(res):
    return [c.kind for c in res.changes]


def severities(res):
    return [c.severity for c in res.changes]


def diff(a, b):
    """Compare two snapshots through a serialize round-trip, like real usage."""
    return diff_snapshots(roundtrip(a), roundtrip(b))


# -- severity ordering --------------------------------------------------------

def test_severity_rank_direction():
    """Lower rank = more severe. Get this backwards and --fail-on never fires."""
    assert SEVERITY_RANK[BREAKING] < SEVERITY_RANK[RISKY]
    assert SEVERITY_RANK[RISKY] < SEVERITY_RANK[NEW]
    assert SEVERITY_RANK[NEW] < SEVERITY_RANK[SAFE]


def test_at_least_threshold_semantics():
    res = diff(
        snapshot(tools=[tool("a", "one")]),
        snapshot(tools=[tool("a", "two")]),
    )
    assert res.changes and res.max_severity == RISKY
    assert res.at_least(RISKY) is True
    assert res.at_least(BREAKING) is False
    assert res.at_least(SAFE) is True


def test_empty_diff_has_no_max_severity():
    res = diff(snapshot(tools=[tool("a")]), snapshot(tools=[tool("a")]))
    assert res.changes == []
    assert res.max_severity is None
    assert res.at_least(SAFE) is False
    assert res.counts == {BREAKING: 0, RISKY: 0, NEW: 0, SAFE: 0}


# -- tools --------------------------------------------------------------------

def test_tool_removed_is_breaking():
    res = diff(snapshot(tools=[tool("a"), tool("b")]), snapshot(tools=[tool("a")]))
    assert "tool_removed" in kinds(res)
    change = next(c for c in res.changes if c.kind == "tool_removed")
    assert change.severity == BREAKING
    assert change.subject == "tools/b"


def test_tool_added_is_new():
    res = diff(snapshot(tools=[tool("a")]), snapshot(tools=[tool("a"), tool("b")]))
    change = next(c for c in res.changes if c.kind == "tool_added")
    assert change.severity == NEW


def test_description_change_is_risky_not_breaking():
    res = diff(
        snapshot(tools=[tool("a", "read a file")]),
        snapshot(tools=[tool("a", "read a file (v2)")]),
    )
    change = next(c for c in res.changes if c.kind == "tool_description_changed")
    assert change.severity == RISKY


def test_new_required_arg_is_breaking():
    res = diff(
        snapshot(tools=[tool("a", props={"p": {"type": "string"}})]),
        snapshot(tools=[tool("a", props={"p": {"type": "string"},
                                         "q": {"type": "string"}}, required=["q"])]),
    )
    assert "arg_added_required" in kinds(res)


def test_new_optional_arg_is_safe():
    res = diff(
        snapshot(tools=[tool("a", props={"p": {"type": "string"}})]),
        snapshot(tools=[tool("a", props={"p": {"type": "string"},
                                         "q": {"type": "string"}})]),
    )
    change = next(c for c in res.changes if c.kind == "arg_added_optional")
    assert change.severity == SAFE


def test_removed_required_arg_is_breaking():
    res = diff(
        snapshot(tools=[tool("a", props={"p": {}, "q": {}}, required=["p", "q"])]),
        snapshot(tools=[tool("a", props={"p": {}}, required=["p"])]),
    )
    change = next(c for c in res.changes if c.kind == "arg_removed_required")
    assert change.severity == BREAKING


def test_removed_optional_arg_is_safe():
    res = diff(
        snapshot(tools=[tool("a", props={"p": {}, "q": {}}, required=["p"])]),
        snapshot(tools=[tool("a", props={"p": {}}, required=["p"])]),
    )
    change = next(c for c in res.changes if c.kind == "arg_removed_optional")
    assert change.severity == SAFE


def test_arg_becoming_required_is_breaking():
    res = diff(
        snapshot(tools=[tool("a", props={"p": {}})]),
        snapshot(tools=[tool("a", props={"p": {}}, required=["p"])]),
    )
    assert "arg_became_required" in kinds(res)
    assert next(c for c in res.changes if c.kind == "arg_became_required").severity == BREAKING


def test_arg_becoming_optional_is_safe():
    res = diff(
        snapshot(tools=[tool("a", props={"p": {}}, required=["p"])]),
        snapshot(tools=[tool("a", props={"p": {}})]),
    )
    assert "arg_became_optional" in kinds(res)
    assert next(c for c in res.changes if c.kind == "arg_became_optional").severity == SAFE


def test_integer_to_number_is_safe_widening():
    res = diff(
        snapshot(tools=[tool("a", props={"n": {"type": "integer"}})]),
        snapshot(tools=[tool("a", props={"n": {"type": "number"}})]),
    )
    assert "arg_type_widened" in kinds(res)


@pytest.mark.parametrize(
    "before,after",
    [("string", "array"), ("number", "integer"), ("array", "string"), ("object", "string")],
)
def test_incompatible_type_change_is_breaking(before, after):
    """JSON Schema types are disjoint; only integer->number is a widening.
    Widening an *input* type to a disjoint one breaks existing callers."""
    res = diff(
        snapshot(tools=[tool("a", props={"p": {"type": before}})]),
        snapshot(tools=[tool("a", props={"p": {"type": after}})]),
    )
    assert "arg_type_narrowed" in kinds(res)


def test_type_removed_is_widening():
    res = diff(
        snapshot(tools=[tool("a", props={"p": {"type": "string"}})]),
        snapshot(tools=[tool("a", props={"p": {}})]),
    )
    assert "arg_type_widened" in kinds(res)


def test_type_added_is_narrowing():
    res = diff(
        snapshot(tools=[tool("a", props={"p": {}})]),
        snapshot(tools=[tool("a", props={"p": {"type": "string"}})]),
    )
    assert "arg_type_narrowed" in kinds(res)


def test_enum_member_removed_is_breaking():
    res = diff(
        snapshot(tools=[tool("a", props={"m": {"type": "string",
                                               "enum": ["fast", "deep"]}})]),
        snapshot(tools=[tool("a", props={"m": {"type": "string", "enum": ["fast"]}})]),
    )
    assert "arg_enum_narrowed" in kinds(res)
    assert next(c for c in res.changes if c.kind == "arg_enum_narrowed").severity == BREAKING


def test_enum_member_added_is_safe():
    res = diff(
        snapshot(tools=[tool("a", props={"m": {"type": "string", "enum": ["fast"]}})]),
        snapshot(tools=[tool("a", props={"m": {"type": "string",
                                               "enum": ["fast", "deep"]}})]),
    )
    assert "arg_enum_widened" in kinds(res)


def test_default_change_is_risky():
    res = diff(
        snapshot(tools=[tool("a", props={"n": {"type": "integer", "default": 5}})]),
        snapshot(tools=[tool("a", props={"n": {"type": "integer", "default": 10}})]),
    )
    assert "arg_default_changed" in kinds(res)


def test_annotations_change_is_risky():
    res = diff(
        snapshot(tools=[tool("a", annotations={"readOnlyHint": True})]),
        snapshot(tools=[tool("a", annotations={"readOnlyHint": False})]),
    )
    assert "tool_annotations_changed" in kinds(res)


def test_reordered_properties_are_not_drift():
    a = snapshot(tools=[tool("a", props={"x": {"type": "string"}, "y": {"type": "string"}})])
    b = snapshot(tools=[tool("a", props={"y": {"type": "string"}, "x": {"type": "string"}})])
    assert diff_snapshots(a, b).changes == []


# -- protocol / capabilities --------------------------------------------------

def test_protocol_version_change_is_risky():
    res = diff(snapshot(protocol="2025-06-18"), snapshot(protocol="2025-03-26"))
    assert "protocol_version_changed" in kinds(res)


def test_server_name_change_is_risky():
    res = diff(
        snapshot(server={"name": "svc", "version": "1"}),
        snapshot(server={"name": "other", "version": "1"}),
    )
    assert "server_name_changed" in kinds(res)


def test_capability_dropped_is_risky():
    res = diff(snapshot(caps={"tools": {}, "prompts": {}}), snapshot(caps={"tools": {}}))
    assert "capability_dropped" in kinds(res)


def test_capability_added_is_new():
    res = diff(snapshot(caps={"tools": {}}), snapshot(caps={"tools": {}, "sampling": {}}))
    change = next(c for c in res.changes if c.kind == "capability_added")
    assert change.severity == NEW


# -- prompts / resources ------------------------------------------------------

def test_prompt_removed_is_breaking():
    p = Prompt(name="p", title=None, description="", arguments=[])
    res = diff(snapshot(prompts=[p]), snapshot())
    assert "prompt_removed" in kinds(res)


def test_prompt_arg_becoming_required_is_breaking():
    a = snapshot(prompts=[Prompt(name="p", title=None, description="",
                                 arguments=[{"name": "x", "description": "",
                                             "required": False}])])
    b = snapshot(prompts=[Prompt(name="p", title=None, description="",
                                 arguments=[{"name": "x", "description": "",
                                             "required": True}])])
    assert "prompt_arg_required_changed" in kinds(diff(a, b))
    change = next(c for c in diff(a, b).changes if c.kind == "prompt_arg_required_changed")
    assert change.severity == BREAKING


def test_resource_uri_change_is_remove_plus_add():
    a = snapshot(resources=[Resource(uri="file:///a", name="a", title=None,
                                     description="", mime_type=None)])
    b = snapshot(resources=[Resource(uri="file:///b", name="b", title=None,
                                     description="", mime_type=None)])
    ks = kinds(diff(a, b))
    assert "resources_removed" in ks and "resources_added" in ks


def test_resource_description_change_is_risky():
    a = snapshot(resources=[Resource(uri="u", name="n", title=None,
                                     description="old", mime_type=None)])
    b = snapshot(resources=[Resource(uri="u", name="n", title=None,
                                     description="new", mime_type=None)])
    assert "resources_description_changed" in kinds(diff(a, b))


# -- output shape -------------------------------------------------------------

def test_changes_sorted_by_severity_then_subject():
    res = diff(
        snapshot(tools=[tool("a", "one"), tool("z", "x"), tool("gone")]),
        snapshot(tools=[tool("a", "two"), tool("z", "y")]),
    )
    ranks = [SEVERITY_RANK[c.severity] for c in res.changes]
    assert ranks == sorted(ranks)


def test_to_dict_is_json_serializable():
    import json

    res = diff(snapshot(tools=[tool("a", "one")]), snapshot(tools=[tool("a", "two")]))
    payload = json.dumps(res.to_dict())
    assert "tool_description_changed" in payload


def test_filtered_and_max_severity():
    res = diff(
        snapshot(tools=[tool("a", "one"), tool("b")]),
        snapshot(tools=[tool("a", "two")]),
    )
    breaking_only = res.filtered(BREAKING)
    assert all(c.severity == BREAKING for c in breaking_only)
    assert len(breaking_only) == 1


# -- nested schemas ----------------------------------------------------------
# The digest hashes nested schemas; the diff must report them, otherwise
# verify() sees a fingerprint change with zero findings and passes CI.

def _with_cfg(props, required=None):
    cfg = {"type": "object", "properties": props}
    if required:
        cfg["required"] = required
    return snapshot(tools=[tool("t", props={"cfg": cfg})])


def test_nested_required_added_is_breaking_with_full_path():
    a = _with_cfg({"host": {"type": "string"}})
    b = _with_cfg({"host": {"type": "string"}}, ["host"])
    assert a.fingerprint != b.fingerprint  # guard: digest already sees this
    res = diff(a, b)
    change = next(c for c in res.changes if c.kind == "arg_became_required")
    assert change.severity == BREAKING
    assert change.subject == "tools/t/cfg/host"
    assert res.at_least(BREAKING)


def test_nested_required_removed_is_safe():
    a = _with_cfg({"host": {"type": "string"}}, ["host"])
    b = _with_cfg({"host": {"type": "string"}})
    change = next(c for c in diff(a, b).changes if c.kind == "arg_became_optional")
    assert change.severity == SAFE


def test_nested_type_narrowed_is_breaking():
    a = _with_cfg({"n": {"type": ["string", "integer"]}})
    b = _with_cfg({"n": {"type": "integer"}})
    change = next(c for c in diff(a, b).changes if c.kind == "arg_type_narrowed")
    assert change.severity == BREAKING
    assert change.subject == "tools/t/cfg/n"


def test_nested_type_widened_is_safe():
    a = _with_cfg({"n": {"type": "integer"}})
    b = _with_cfg({"n": {"type": ["integer", "string"]}})
    change = next(c for c in diff(a, b).changes if c.kind == "arg_type_widened")
    assert change.severity == SAFE


def test_nested_optional_arg_added_is_safe():
    a = _with_cfg({"host": {"type": "string"}})
    b = _with_cfg({"host": {"type": "string"}, "port": {"type": "integer"}})
    change = next(c for c in diff(a, b).changes if c.kind == "arg_added_optional")
    assert change.severity == SAFE
    assert change.subject == "tools/t/cfg/port"


def test_nested_array_item_type_narrowed_is_breaking():
    a = _with_cfg({"ids": {"type": "array", "items": {"type": ["string", "integer"]}}})
    b = _with_cfg({"ids": {"type": "array", "items": {"type": "integer"}}})
    change = next(c for c in diff(a, b).changes if c.kind == "arg_type_narrowed")
    assert change.severity == BREAKING
    assert change.subject == "tools/t/cfg/ids[]/item"


def test_nested_additional_properties_false_is_breaking():
    a = _with_cfg({"host": {"type": "string"}})
    b = snapshot(tools=[tool("t", props={
        "cfg": {"type": "object", "properties": {"host": {"type": "string"}},
                "additionalProperties": False}
    })])
    change = next(
        c for c in diff(a, b).changes
        if c.kind == "nested_additional_properties_changed"
    )
    assert change.severity == BREAKING
    assert change.subject == "tools/t/cfg"


def test_deep_nested_change_still_reported():
    def wrap(inner, n):
        for _ in range(n):
            inner = {"type": "object", "properties": {"level": inner}}
        return inner
    a = snapshot(tools=[tool("t", props={"cfg": wrap({"type": "string"}, 5)})])
    b = snapshot(tools=[tool("t", props={"cfg": wrap({"type": "integer"}, 5)})])
    res = diff(a, b)
    assert any(c.severity == BREAKING for c in res.changes)
    assert all("level" in c.subject for c in res.changes)


def test_non_dict_property_schema_does_not_crash():
    # Snapshot normalization maps booleans to {}, so build Tool objects
    # directly: the diff engine must survive hand-crafted / older lockfiles.
    from mcplock.snapshot import Tool

    def with_flag(value):
        t = tool("t")
        return snapshot(tools=[Tool(
            name=t.name, title=None, description=t.description,
            input_schema={"type": "object", "properties": {"flag": value}},
            output_schema=None, annotations={},
        )])

    res = diff_snapshots(with_flag(True), with_flag({}))
    assert any(ch.kind == "arg_schema_shape_changed" for ch in res.changes)


def test_enum_introduced_is_breaking():
    """An enum appearing where there was none closes an open value set: any
    other value a caller already sends now fails validation."""
    res = diff(
        snapshot(tools=[tool("a", props={"m": {"type": "string"}})]),
        snapshot(tools=[tool("a", props={"m": {"type": "string", "enum": ["fast"]}})]),
    )
    assert "arg_enum_introduced" in kinds(res)
    assert next(c for c in res.changes if c.kind == "arg_enum_introduced").severity == BREAKING


def test_enum_removed_is_safe():
    res = diff(
        snapshot(tools=[tool("a", props={"m": {"type": "string", "enum": ["fast"]}})]),
        snapshot(tools=[tool("a", props={"m": {"type": "string"}})]),
    )
    assert "arg_constraint_removed" in kinds(res)
    assert next(c for c in res.changes if c.kind == "arg_constraint_removed").severity == SAFE


def test_prompt_arg_missing_required_key_does_not_crash():
    """A hand-edited lockfile may omit `required`; reading a["required"] used
    to raise KeyError and abort the diff. It is treated as not-required."""
    a = snapshot(prompts=[Prompt(name="p", title=None, description="",
                                 arguments=[{"name": "x", "description": ""}])])
    b = snapshot(prompts=[Prompt(name="p", title=None, description="",
                                 arguments=[{"name": "x", "description": "",
                                             "required": True}])])
    # missing -> explicit True is a required change, not a crash
    assert "prompt_arg_required_changed" in kinds(diff(a, b))
