"""Animated Unicode box-drawing flow diagram renderer."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from rich.cells import cell_len
from rich.text import Text

from wthdic.models import Diagram, DiagramEdge, DiagramNode


@dataclass(frozen=True)
class _BoxStyle:
    top_left: str
    top_right: str
    bottom_left: str
    bottom_right: str
    horiz: str
    vert: str
    border_style: str
    title_style: str
    hint_style: str
    badge: str
    badge_style: str


_PULSE_FRAMES: tuple[_BoxStyle, ...] = (
    _BoxStyle(
        top_left="┏",
        top_right="┓",
        bottom_left="┗",
        bottom_right="┛",
        horiz="━",
        vert="┃",
        border_style="bold bright_cyan",
        title_style="bold bright_white",
        hint_style="cyan",
        badge="◆",
        badge_style="bold bright_cyan",
    ),
    _BoxStyle(
        top_left="╔",
        top_right="╗",
        bottom_left="╚",
        bottom_right="╝",
        horiz="═",
        vert="║",
        border_style="bold bright_green",
        title_style="bold bright_white",
        hint_style="bright_green",
        badge="◉",
        badge_style="bold bright_green",
    ),
    _BoxStyle(
        top_left="┏",
        top_right="┓",
        bottom_left="┗",
        bottom_right="┛",
        horiz="━",
        vert="┃",
        border_style="bold bright_yellow",
        title_style="bold bright_white",
        hint_style="yellow",
        badge="◆",
        badge_style="bold bright_yellow",
    ),
    _BoxStyle(
        top_left="╔",
        top_right="╗",
        bottom_left="╚",
        bottom_right="╝",
        horiz="═",
        vert="║",
        border_style="bold bright_cyan",
        title_style="bold bright_white",
        hint_style="bright_cyan",
        badge="◉",
        badge_style="bold bright_cyan",
    ),
)

_INACTIVE_STYLE = _BoxStyle(
    top_left="┌",
    top_right="┐",
    bottom_left="└",
    bottom_right="┘",
    horiz="─",
    vert="│",
    border_style="bright_black",
    title_style="white",
    hint_style="dim white",
    badge="○",
    badge_style="bright_black",
)

_VISITED_STYLE = _BoxStyle(
    top_left="┌",
    top_right="┐",
    bottom_left="└",
    bottom_right="┘",
    horiz="─",
    vert="│",
    border_style="green",
    title_style="white",
    hint_style="dim white",
    badge="✓",
    badge_style="bold green",
)


def order_nodes(diagram: Diagram) -> list[DiagramNode]:
    """Topologically order diagram nodes while preserving declaration order as tie-breaker.

    Gracefully handles disconnected graphs and cycles without dropping any node.
    """
    nodes = diagram.nodes
    index_of = {node.id: idx for idx, node in enumerate(nodes)}
    by_id = {node.id: node for node in nodes}

    indegree: dict[str, int] = {node.id: 0 for node in nodes}
    outgoing: dict[str, list[str]] = {node.id: [] for node in nodes}

    for edge in diagram.edges:
        if edge.source == edge.target:
            continue
        outgoing[edge.source].append(edge.target)
        indegree[edge.target] += 1

    ready: deque[str] = deque(
        sorted((nid for nid, deg in indegree.items() if deg == 0), key=lambda nid: index_of[nid])
    )
    ordered_ids: list[str] = []
    visited: set[str] = set()

    while ready:
        current = ready.popleft()
        if current in visited:
            continue
        visited.add(current)
        ordered_ids.append(current)

        newly_ready: list[str] = []
        for nxt in outgoing[current]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0 and nxt not in visited:
                newly_ready.append(nxt)
        if newly_ready:
            combined = sorted(list(ready) + newly_ready, key=lambda nid: index_of[nid])
            ready = deque(combined)

    # Append any nodes involved in cycles in their original declaration order.
    for node in nodes:
        if node.id not in visited:
            ordered_ids.append(node.id)

    return [by_id[nid] for nid in ordered_ids]


def _truncate_cells(text: str, max_cells: int) -> str:
    """Truncate text so its terminal cell width never exceeds max_cells."""
    if max_cells <= 0:
        return ""
    if cell_len(text) <= max_cells:
        return text
    if max_cells == 1:
        return "…"
    out: list[str] = []
    used = 0
    limit = max_cells - 1
    for ch in text:
        w = cell_len(ch)
        if used + w > limit:
            break
        out.append(ch)
        used += w
    return "".join(out) + "…"


def _pad_cells(text: str, target_cells: int, center: bool = False) -> str:
    """Pad text with spaces to exactly target_cells display columns."""
    clipped = _truncate_cells(text, target_cells)
    pad = max(0, target_cells - cell_len(clipped))
    if center:
        left = pad // 2
        right = pad - left
        return (" " * left) + clipped + (" " * right)
    return clipped + (" " * pad)


def _short_hint(file_hint: str, max_cells: int) -> str:
    """Compact a file path hint if it's longer than the available box width."""
    if not file_hint:
        return ""
    if cell_len(file_hint) <= max_cells:
        return file_hint
    parts = file_hint.replace("\\", "/").split("/")
    if len(parts) >= 2:
        compact = f"…/{parts[-1]}"
        if cell_len(compact) <= max_cells:
            return compact
    return _truncate_cells(file_hint, max_cells)


def _select_box_style(
    node_id: str,
    active_node: str,
    pulse_phase: int,
    visited_nodes: set[str],
) -> _BoxStyle:
    if node_id == active_node:
        return _PULSE_FRAMES[pulse_phase % len(_PULSE_FRAMES)]
    if node_id in visited_nodes:
        return _VISITED_STYLE
    return _INACTIVE_STYLE


def _render_node_box(
    node: DiagramNode,
    inner_width: int,
    style: _BoxStyle,
) -> list[Text]:
    """Render a single 4-line Unicode box as a list of Rich Text lines."""
    content_width = max(4, inner_width - 2)  # 1 space padding left & right

    top = Text(
        f"{style.top_left}{style.horiz * inner_width}{style.top_right}",
        style=style.border_style,
    )

    # Line 1: badge + label
    badge_prefix = f"{style.badge} "
    label_budget = max(1, content_width - cell_len(badge_prefix))
    label_padded = _pad_cells(node.label, label_budget, center=False)
    line1 = Text()
    line1.append(style.vert, style=style.border_style)
    line1.append(" ")
    line1.append(badge_prefix, style=style.badge_style)
    line1.append(label_padded, style=style.title_style)
    line1.append(" ")
    line1.append(style.vert, style=style.border_style)

    # Line 2: subtle file_hint (or blank)
    hint_text = _short_hint(node.file_hint, content_width)
    hint_padded = _pad_cells(hint_text, content_width, center=False)
    line2 = Text()
    line2.append(style.vert, style=style.border_style)
    line2.append(" ")
    line2.append(hint_padded, style=style.hint_style)
    line2.append(" ")
    line2.append(style.vert, style=style.border_style)

    bottom = Text(
        f"{style.bottom_left}{style.horiz * inner_width}{style.bottom_right}",
        style=style.border_style,
    )

    return [top, line1, line2, bottom]


def _render_horizontal_connector(
    edge: DiagramEdge | None,
    connector_width: int,
    active_node: str,
) -> list[Text]:
    """Render a 4-line horizontal arrow connector between two adjacent boxes."""
    blank = Text(" " * connector_width)
    if edge is None:
        return [blank.copy(), blank.copy(), blank.copy(), blank.copy()]

    is_active = edge.source == active_node or edge.target == active_node
    arrow_style = "bold bright_cyan" if is_active else "bright_black"
    label_style = "cyan" if is_active else "dim white"

    label_line = Text(" " * connector_width)
    if edge.label:
        label_str = _pad_cells(edge.label, connector_width, center=True)
        label_line = Text(label_str, style=label_style)

    shaft_len = max(1, connector_width - 1)
    arrow_line = Text(("─" * shaft_len) + "▸", style=arrow_style)

    return [blank.copy(), label_line, arrow_line, blank.copy()]


def _render_vertical_diagram(
    ordered: list[DiagramNode],
    edge_lookup: dict[tuple[str, str], DiagramEdge],
    all_edges: list[DiagramEdge],
    active_node: str,
    pulse_phase: int,
    visited_nodes: set[str],
    width: int,
) -> Text:
    """Render a clean vertical stacked diagram for narrow terminals."""
    box_outer_width = max(24, min(40, width - 2))
    inner_width = box_outer_width - 2
    left_pad = max(0, (width - box_outer_width) // 2)
    center_offset = left_pad + box_outer_width // 2

    lines: list[Text] = []
    drawn_edges: set[tuple[str, str]] = set()

    for idx, node in enumerate(ordered):
        style = _select_box_style(node.id, active_node, pulse_phase, visited_nodes)
        for box_line in _render_node_box(node, inner_width, style):
            row = Text(" " * left_pad)
            row.append_text(box_line)
            lines.append(row)

        if idx < len(ordered) - 1:
            nxt = ordered[idx + 1]
            edge = edge_lookup.get((node.id, nxt.id))
            if edge is not None:
                drawn_edges.add((edge.source, edge.target))
                is_active = edge.source == active_node or edge.target == active_node
                arrow_style = "bold bright_cyan" if is_active else "bright_black"
                stem = Text(" " * center_offset)
                stem.append("│", style=arrow_style)
                if edge.label:
                    stem.append(f" {edge.label}", style="cyan" if is_active else "dim white")
                tip = Text(" " * center_offset)
                tip.append("▾", style=arrow_style)
                lines.append(stem)
                lines.append(tip)
            else:
                lines.append(Text(""))

    _append_extra_edges_legend(lines, ordered, all_edges, drawn_edges, active_node, width)
    return _join_lines(lines)


def _append_extra_edges_legend(
    lines: list[Text],
    ordered: list[DiagramNode],
    all_edges: list[DiagramEdge],
    drawn_edges: set[tuple[str, str]],
    active_node: str,
    width: int,
) -> None:
    """Append a compact summary line for any non-adjacent/branching edges not drawn inline."""
    remaining = [e for e in all_edges if (e.source, e.target) not in drawn_edges]
    if not remaining:
        return

    labels_by_id = {node.id: node.label for node in ordered}
    legend = Text("  Flows: ", style="dim white")
    for idx, edge in enumerate(remaining):
        if idx > 0:
            legend.append("   ·   ", style="bright_black")
        is_active = edge.source == active_node or edge.target == active_node
        style = "cyan" if is_active else "dim white"
        src = labels_by_id.get(edge.source, edge.source)
        dst = labels_by_id.get(edge.target, edge.target)
        part = f"{src} ──({edge.label})──▸ {dst}" if edge.label else f"{src} ──▸ {dst}"
        legend.append(part, style=style)

    if cell_len(legend.plain) > width:
        legend = Text(_truncate_cells(legend.plain, max(10, width - 1)), style="dim white")
    lines.append(Text(""))
    lines.append(legend)


def _join_lines(lines: list[Text]) -> Text:
    out = Text()
    for idx, line in enumerate(lines):
        if idx > 0:
            out.append("\n")
        out.append_text(line)
    return out


def render_diagram(
    diagram: Diagram,
    active_node: str,
    pulse_phase: int = 0,
    width: int = 100,
    visited_nodes: set[str] | None = None,
) -> Text:
    """Render the walkthrough architecture diagram as styled Rich Text.

    Automatically adapts between multi-row horizontal flow on wide terminals
    and compact stacked vertical flow on narrow terminals.
    """
    visited = visited_nodes or set()
    ordered = order_nodes(diagram)
    edge_lookup: dict[tuple[str, str], DiagramEdge] = {
        (edge.source, edge.target): edge for edge in diagram.edges
    }

    usable_width = max(28, width)
    if usable_width < 58 or len(ordered) == 1:
        return _render_vertical_diagram(
            ordered=ordered,
            edge_lookup=edge_lookup,
            all_edges=diagram.edges,
            active_node=active_node,
            pulse_phase=pulse_phase,
            visited_nodes=visited,
            width=usable_width,
        )

    # Determine connector width based on whether edges have labels.
    has_labels = any(bool(edge.label) for edge in diagram.edges)
    connector_width = 9 if has_labels else 5
    if usable_width < 85:
        connector_width = 7 if has_labels else 4

    # Pick how many nodes fit cleanly per row; allow slightly tighter boxes/connectors
    # if it lets the entire diagram sit cleanly on a single row without wrapping.
    min_box_outer = 18
    if has_labels and len(ordered) >= 4:
        single_row_conn = 7
        needed_for_one_row = len(ordered) * 17 + (len(ordered) - 1) * single_row_conn
        if needed_for_one_row <= usable_width:
            connector_width = single_row_conn
            min_box_outer = 17

    max_per_row = max(
        1, (usable_width + connector_width) // (min_box_outer + connector_width)
    )
    per_row = min(len(ordered), max_per_row)

    # Compute ideal inner width for boxes in the widest row.
    row_connectors = max(0, per_row - 1) * connector_width
    raw_box_outer = (usable_width - row_connectors) // per_row
    box_outer_width = max(min_box_outer, min(26, raw_box_outer))
    inner_width = box_outer_width - 2

    rows: list[list[DiagramNode]] = [
        ordered[i : i + per_row] for i in range(0, len(ordered), per_row)
    ]

    lines: list[Text] = []
    drawn_edges: set[tuple[str, str]] = set()

    for row_idx, row_nodes in enumerate(rows):
        row_total_width = (
            len(row_nodes) * box_outer_width
            + max(0, len(row_nodes) - 1) * connector_width
        )
        left_pad = max(0, (usable_width - row_total_width) // 2)

        row_lines = [Text(" " * left_pad) for _ in range(4)]

        for col_idx, node in enumerate(row_nodes):
            style = _select_box_style(node.id, active_node, pulse_phase, visited)
            box_lines = _render_node_box(node, inner_width, style)
            for line_i in range(4):
                row_lines[line_i].append_text(box_lines[line_i])

            if col_idx < len(row_nodes) - 1:
                nxt = row_nodes[col_idx + 1]
                edge = edge_lookup.get((node.id, nxt.id))
                if edge is not None:
                    drawn_edges.add((edge.source, edge.target))
                conn_lines = _render_horizontal_connector(edge, connector_width, active_node)
                for line_i in range(4):
                    row_lines[line_i].append_text(conn_lines[line_i])

        lines.extend(row_lines)

        # Row-to-row bridge connector if wrapping across multiple rows.
        if row_idx < len(rows) - 1:
            last_of_row = row_nodes[-1]
            first_of_next = rows[row_idx + 1][0]
            bridge_edge = edge_lookup.get((last_of_row.id, first_of_next.id))
            if bridge_edge is not None:
                drawn_edges.add((bridge_edge.source, bridge_edge.target))
                is_active = (
                    bridge_edge.source == active_node or bridge_edge.target == active_node
                )
                arrow_style = "bold bright_cyan" if is_active else "bright_black"
                next_row_len = len(rows[row_idx + 1])
                next_total_width = (
                    next_row_len * box_outer_width
                    + max(0, next_row_len - 1) * connector_width
                )
                next_left_pad = max(0, (usable_width - next_total_width) // 2)

                src_col = left_pad + row_total_width - box_outer_width // 2
                dst_col = next_left_pad + box_outer_width // 2

                if src_col == dst_col:
                    bridge = Text(" " * src_col)
                    bridge.append("▾", style=arrow_style)
                    lines.append(bridge)
                else:
                    low = min(src_col, dst_col)
                    high = max(src_col, dst_col)
                    span = max(0, high - low - 1)
                    if src_col > dst_col:
                        # Step down from right, travel left, turn down to first box of next row.
                        mid = Text(" " * dst_col)
                        mid.append("┌" + ("─" * span) + "┘", style=arrow_style)
                        if bridge_edge.label:
                            mid.append(
                                f" {bridge_edge.label}",
                                style="cyan" if is_active else "dim white",
                            )
                        tip = Text(" " * dst_col)
                        tip.append("▾", style=arrow_style)
                        lines.append(mid)
                        lines.append(tip)
                    else:
                        mid = Text(" " * src_col)
                        mid.append("└" + ("─" * span) + "┐", style=arrow_style)
                        tip = Text(" " * dst_col)
                        tip.append("▾", style=arrow_style)
                        lines.append(mid)
                        lines.append(tip)
            else:
                lines.append(Text(""))

    _append_extra_edges_legend(
        lines, ordered, diagram.edges, drawn_edges, active_node, usable_width
    )
    return _join_lines(lines)
