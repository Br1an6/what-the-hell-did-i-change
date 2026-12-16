"""Unit tests for Pydantic walkthrough schema validation."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from wthdic.demo_data import get_demo_walkthrough
from wthdic.models import Walkthrough


def _minimal_payload() -> dict:
    return {
        "title": "Sample Change",
        "diagram": {
            "nodes": [
                {"id": "a", "label": "Model", "file_hint": "src/model.py"},
                {"id": "b", "label": "API", "file_hint": "src/api.py"},
            ],
            "edges": [{"from": "a", "to": "b", "label": "serializes"}],
        },
        "steps": [
            {
                "id": 1,
                "title": "Add field",
                "active_node": "a",
                "file_path": "src/model.py",
                "diff_hunk": "@@ -1,2 +1,3 @@\n+    email: str",
                "explanation": ["Adds required email field.", "Ensures validation at ingress."],
                "narration": "First, we added an email field to the core model.",
            }
        ],
    }


def test_demo_walkthrough_roundtrip() -> None:
    demo = get_demo_walkthrough()
    dumped = demo.model_dump_json(by_alias=True)
    reloaded = Walkthrough.from_json_text(dumped)
    assert reloaded.title == demo.title
    assert len(reloaded.diagram.nodes) == len(demo.diagram.nodes)
    assert len(reloaded.steps) == len(demo.steps)


def test_schema_contains_wire_aliases() -> None:
    schema = Walkthrough.json_schema_dict()
    edge_props = schema["$defs"]["DiagramEdge"]["properties"]
    assert "from" in edge_props
    assert "to" in edge_props
    assert "title" in schema["properties"]
    assert "diagram" in schema["properties"]
    assert "steps" in schema["properties"]


def test_string_and_list_explanation_normalization() -> None:
    payload = _minimal_payload()
    payload["steps"][0]["explanation"] = "- First bullet\n- Second bullet"
    wt = Walkthrough.from_json_text(json.dumps(payload))
    assert wt.steps[0].explanation_bullets == ["First bullet", "Second bullet"]


def test_rejects_duplicate_node_ids() -> None:
    payload = _minimal_payload()
    payload["diagram"]["nodes"].append({"id": "a", "label": "Duplicate", "file_hint": ""})
    with pytest.raises(ValidationError, match="Duplicate diagram node id"):
        Walkthrough.model_validate(payload)


def test_rejects_unknown_edge_endpoints() -> None:
    payload = _minimal_payload()
    payload["diagram"]["edges"].append({"from": "a", "to": "missing"})
    with pytest.raises(ValidationError, match="unknown 'to' node id"):
        Walkthrough.model_validate(payload)


def test_rejects_unknown_step_active_node() -> None:
    payload = _minimal_payload()
    payload["steps"][0]["active_node"] = "ghost"
    with pytest.raises(ValidationError, match="unknown active_node"):
        Walkthrough.model_validate(payload)


def test_rejects_extra_unknown_fields() -> None:
    payload = _minimal_payload()
    payload["unexpected_key"] = True
    with pytest.raises(ValidationError):
        Walkthrough.model_validate(payload)


def test_optional_step_references_validation() -> None:
    payload = _minimal_payload()
    wt_default = Walkthrough.model_validate(payload)
    assert wt_default.steps[0].references == []

    payload["steps"][0]["references"] = [
        {
            "label": "API Design Doc",
            "source": "Google Docs",
            "url": "https://docs.google.com/document/d/123",
        },
        {"label": "billing-worker caller", "source": "Code RAG"},
    ]
    wt_with_refs = Walkthrough.model_validate(payload)
    assert len(wt_with_refs.steps[0].references) == 2
    assert wt_with_refs.steps[0].references[0].source == "Google Docs"
    assert wt_with_refs.steps[0].references[1].url is None


def test_optional_step_example_normalization() -> None:
    payload = _minimal_payload()
    assert Walkthrough.model_validate(payload).steps[0].example is None

    payload["steps"][0]["example"] = "   "
    assert Walkthrough.model_validate(payload).steps[0].example is None

    payload["steps"][0]["example"] = "  Sending a blank email now returns HTTP 422.  "
    wt = Walkthrough.model_validate(payload)
    assert wt.steps[0].example == "Sending a blank email now returns HTTP 422."

