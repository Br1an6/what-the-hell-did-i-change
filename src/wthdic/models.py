"""Pydantic data models for wthdic walkthrough payloads."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DiagramNode(BaseModel):
    """A single architectural component or stage in the walkthrough flow diagram."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1, description="Unique identifier for the diagram node.")
    label: str = Field(..., min_length=1, description="Short display name for the node.")
    file_hint: str = Field(
        default="",
        description="Optional file or module hint displayed beneath the node label.",
    )

    @field_validator("id", "label")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped


class DiagramEdge(BaseModel):
    """A directed connection between two diagram nodes."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    source: str = Field(
        ...,
        alias="from",
        min_length=1,
        description="Source node id.",
    )
    target: str = Field(
        ...,
        alias="to",
        min_length=1,
        description="Destination node id.",
    )
    label: str | None = Field(
        default=None,
        description="Optional short label describing data or control flow along this edge.",
    )

    @field_validator("source", "target")
    @classmethod
    def _strip_endpoint(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("edge endpoint must not be blank")
        return stripped


class Diagram(BaseModel):
    """High-level architecture flow diagram connecting changed components."""

    model_config = ConfigDict(extra="forbid")

    nodes: list[DiagramNode] = Field(
        ...,
        min_length=1,
        description="Ordered list of architectural nodes.",
    )
    edges: list[DiagramEdge] = Field(
        default_factory=list,
        description="Directed edges showing flow between nodes.",
    )

    @model_validator(mode="after")
    def _validate_graph(self) -> Diagram:
        seen_ids: set[str] = set()
        for node in self.nodes:
            if node.id in seen_ids:
                raise ValueError(f"Duplicate diagram node id: {node.id!r}")
            seen_ids.add(node.id)

        for edge in self.edges:
            if edge.source not in seen_ids:
                raise ValueError(
                    f"Edge references unknown 'from' node id: {edge.source!r}"
                )
            if edge.target not in seen_ids:
                raise ValueError(
                    f"Edge references unknown 'to' node id: {edge.target!r}"
                )
        return self

    def node_map(self) -> dict[str, DiagramNode]:
        """Return a mapping of node id to DiagramNode."""
        return {node.id: node for node in self.nodes}


class StepReference(BaseModel):
    """Optional external context citation (e.g., private docs, tickets, or cross-repo code RAG)."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, description="Short human-readable citation label.")
    source: str = Field(
        default="",
        description="Optional source tag like 'Google Docs', 'Code RAG', 'Confluence', or 'Jira'.",
    )
    url: str | None = Field(
        default=None,
        description="Optional URL rendered as a clickable terminal link (OSC 8).",
    )

    @field_validator("label")
    @classmethod
    def _strip_label(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("reference label must not be blank")
        return stripped

    @field_validator("source", mode="before")
    @classmethod
    def _normalize_source(cls, value: str | None) -> str:
        return value.strip() if isinstance(value, str) else ""

    @field_validator("url")
    @classmethod
    def _strip_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class WalkthroughStep(BaseModel):
    """A single guided step in the diff walkthrough."""

    model_config = ConfigDict(extra="forbid")

    id: int | str = Field(..., description="Step index or unique identifier.")
    title: str = Field(..., min_length=1, description="Concise headline for this change.")
    active_node: str = Field(
        ...,
        min_length=1,
        description="Node id from diagram.nodes to highlight and pulse for this step.",
    )
    file_path: str = Field(
        ...,
        min_length=1,
        description="Relative file path associated with this change.",
    )
    diff_hunk: str = Field(
        ...,
        min_length=1,
        description="Concise unified diff snippet for this step.",
    )
    explanation: str | list[str] = Field(
        ...,
        description="2-4 bullet points or a short paragraph explaining what changed and why.",
    )
    example: str | None = Field(
        default=None,
        description=(
            "Optional concrete, plain-English walkthrough example "
            "(input -> what happens -> output) that makes the change click."
        ),
    )
    narration: str = Field(
        ...,
        min_length=1,
        description=(
            "Conversational 1-3 sentence script optimized for text-to-speech "
            "(avoid raw symbols or file paths)."
        ),
    )
    references: list[StepReference] = Field(
        default_factory=list,
        description=(
            "Optional citations from custom/private MCP or RAG tools "
            "(design docs, cross-repo callers, tickets)."
        ),
    )

    @field_validator("title", "active_node", "file_path", "narration")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @field_validator("example")
    @classmethod
    def _strip_example(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("explanation")
    @classmethod
    def _validate_explanation(cls, value: str | list[str]) -> str | list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("explanation must not be blank")
            return stripped
        cleaned = [item.strip() for item in value if item and item.strip()]
        if not cleaned:
            raise ValueError("explanation list must contain at least one non-empty bullet")
        return cleaned

    @property
    def explanation_bullets(self) -> list[str]:
        """Return explanation normalized as a list of clean bullet strings."""
        if isinstance(self.explanation, list):
            return [item.lstrip("•-* ").strip() for item in self.explanation if item.strip()]
        lines = [line.strip() for line in self.explanation.splitlines() if line.strip()]
        if len(lines) > 1:
            return [line.lstrip("•-* ").strip() for line in lines]
        return lines


class Walkthrough(BaseModel):
    """Top-level payload describing an interactive, narrated diff walkthrough."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        ...,
        min_length=1,
        description="Short summary of the overall change set.",
    )
    diagram: Diagram = Field(..., description="Architecture flow diagram for the changes.")
    steps: list[WalkthroughStep] = Field(
        ...,
        min_length=1,
        description="Ordered narrative steps walking through the diff.",
    )

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be blank")
        return stripped

    @model_validator(mode="after")
    def _validate_step_nodes(self) -> Walkthrough:
        valid_node_ids = {node.id for node in self.diagram.nodes}
        for idx, step in enumerate(self.steps, start=1):
            if step.active_node not in valid_node_ids:
                raise ValueError(
                    f"Step {idx} ({step.title!r}) references unknown active_node "
                    f"{step.active_node!r}; valid node ids: {sorted(valid_node_ids)}"
                )
        return self

    @classmethod
    def from_json_text(cls, raw: str) -> Walkthrough:
        """Parse and strictly validate a Walkthrough from a JSON string."""
        return cls.model_validate_json(raw)

    @classmethod
    def from_json_file(cls, path: Path) -> Walkthrough:
        """Load and strictly validate a Walkthrough from a JSON file path."""
        return cls.from_json_text(path.read_text(encoding="utf-8"))

    @classmethod
    def json_schema_dict(cls) -> dict[str, Any]:
        """Return the JSON Schema dictionary using wire aliases ('from', 'to')."""
        return cls.model_json_schema(by_alias=True)
