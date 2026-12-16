"""Unit tests for Unicode flow diagram layout and pulsing animation."""

from __future__ import annotations

from rich.cells import cell_len

from wthdic.demo_data import get_demo_walkthrough
from wthdic.diagram import order_nodes, render_diagram
from wthdic.models import Diagram, DiagramEdge, DiagramNode


def test_order_nodes_follows_edges_and_handles_cycles() -> None:
    diagram = Diagram(
        nodes=[
            DiagramNode(id="c", label="C"),
            DiagramNode(id="a", label="A"),
            DiagramNode(id="b", label="B"),
        ],
        edges=[
            DiagramEdge(source="a", target="b"),
            DiagramEdge(source="b", target="c"),
            DiagramEdge(source="c", target="b"),  # cycle between b and c
        ],
    )
    ordered_ids = [n.id for n in order_nodes(diagram)]
    assert ordered_ids[0] == "a"
    assert set(ordered_ids) == {"a", "b", "c"}
    assert len(ordered_ids) == 3


def test_render_wide_diagram_fits_width_and_pulses_without_jitter() -> None:
    demo = get_demo_walkthrough()
    width = 110

    frames = [
        render_diagram(demo.diagram, active_node="middleware", pulse_phase=p, width=width)
        for p in range(4)
    ]

    line_counts = [len(frame.plain.splitlines()) for frame in frames]
    assert len(set(line_counts)) == 1, "Pulse frames must keep identical vertical height"

    # Active border alternates between heavy ('┏') and double ('╔') box styles.
    assert "┏" in frames[0].plain
    assert "╔" in frames[1].plain

    for frame in frames:
        for line in frame.plain.splitlines():
            assert cell_len(line) <= width


def test_render_narrow_terminal_degrades_to_vertical() -> None:
    demo = get_demo_walkthrough()
    width = 44
    rendered = render_diagram(demo.diagram, active_node="config", pulse_phase=0, width=width)
    plain = rendered.plain

    assert "▾" in plain
    assert "Rate Limit Config" in plain
    for line in plain.splitlines():
        assert cell_len(line) <= width


def test_render_non_adjacent_branching_edges_in_flows_legend() -> None:
    diagram = Diagram(
        nodes=[
            DiagramNode(id="in", label="Ingress"),
            DiagramNode(id="svc", label="Service"),
            DiagramNode(id="db", label="Database"),
            DiagramNode(id="audit", label="Audit Log"),
        ],
        edges=[
            DiagramEdge(source="in", target="svc", label="rpc"),
            DiagramEdge(source="svc", target="db", label="write"),
            DiagramEdge(source="in", target="audit", label="trace"),
        ],
    )
    rendered = render_diagram(diagram, active_node="in", pulse_phase=0, width=120)
    assert "Flows:" in rendered.plain
    assert "Audit Log" in rendered.plain
    assert "trace" in rendered.plain
