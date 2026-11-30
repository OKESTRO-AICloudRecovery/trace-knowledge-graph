"""서비스 의존 그래프 그림 내보내기: Mermaid(문서·GitHub에 바로 표시), Graphviz DOT.

간선 굵기·색으로 호출 비중과 이상을 드러낸다.
  - 호출 비중(호출자 기준) 상위 간선은 굵게
  - 오류율이 error_threshold 이상이거나 highlight 에 든 간선은 빨간색
  - focus 서비스와 단일 장애점(SPOF)은 노드 모양으로 구분
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .dependency import PropagationPath, single_points_of_failure
from .topology import ServiceGraph

_SAFE = re.compile(r"[^0-9A-Za-z_]")


def _nid(name: str, used: Dict[str, str]) -> str:
    if name not in used:
        base = _SAFE.sub("_", name) or "n"
        nid, i = base, 1
        while nid in used.values():
            i += 1
            nid = f"{base}_{i}"
        used[name] = nid
    return used[name]


def _select_edges(g: ServiceGraph, max_edges: int, min_calls: int) -> List:
    edges = [e for e in g.edges.values() if e.calls >= min_calls]
    edges.sort(key=lambda e: -e.calls)
    return edges[:max_edges]


def _path_edges(paths: Iterable[PropagationPath]) -> Set[Tuple[str, str]]:
    """전파 경로(원인 → 호출자 순서)를 호출 방향 간선 (호출자, 피호출자) 집합으로."""
    out = set()
    for p in paths:
        for a, b in zip(p.path, p.path[1:]):
            out.add((b, a))
    return out


def to_mermaid(g: ServiceGraph, focus: Optional[str] = None, max_edges: int = 60, min_calls: int = 1,
               error_threshold: float = 0.05, highlight: Sequence[Tuple[str, str]] = (),
               paths: Iterable[PropagationPath] = (), direction: str = "LR") -> str:
    """Mermaid flowchart 문자열. README·이슈에 ```mermaid 블록으로 넣으면 GitHub가 그림으로 그린다."""
    used: Dict[str, str] = {}
    hot = set(highlight) | _path_edges(paths)
    spof = {s.service for s in single_points_of_failure(g)}
    edges = _select_edges(g, max_edges, min_calls)
    names = sorted({n for e in edges for n in (e.caller, e.callee)} | ({focus} if focus else set()))
    lines = [f"flowchart {direction}"]
    for n in names:
        i = _nid(n, used)
        node = g.nodes.get(n)
        err = f"<br/>err {node.error_rate:.0%}" if node and node.error_rate > 0 else ""
        label = f"{n}{err}".replace('"', "'")
        shape = ('(["', '"])') if n == focus else (('{{"', '"}}') if n in spof else ('["', '"]'))
        lines.append(f"  {i}{shape[0]}{label}{shape[1]}")
    styles: List[str] = []
    for idx, e in enumerate(edges):
        a, b = _nid(e.caller, used), _nid(e.callee, used)
        share = g.call_share(e)
        label = f"{e.calls}회 · {e.mean_latency_ms:.1f}ms" + (f" · err {e.error_rate:.0%}" if e.errors else "")
        arrow = "==>" if share >= 0.5 else "-->"
        lines.append(f'  {a} {arrow}|"{label}"| {b}')
        if e.error_rate >= error_threshold or e.key in hot:
            styles.append(f"  linkStyle {idx} stroke:#d62728,stroke-width:2px")
    if focus:
        lines.append(f"  style {_nid(focus, used)} fill:#fff3cd,stroke:#b8860b")
    return "\n".join(lines + styles)


def to_dot(g: ServiceGraph, focus: Optional[str] = None, max_edges: int = 200, min_calls: int = 1,
           error_threshold: float = 0.05, highlight: Sequence[Tuple[str, str]] = (),
           paths: Iterable[PropagationPath] = (), rankdir: str = "LR") -> str:
    """Graphviz DOT 문자열 (`dot -Tsvg graph.dot -o graph.svg`)."""
    hot = set(highlight) | _path_edges(paths)
    spof = {s.service for s in single_points_of_failure(g)}
    edges = _select_edges(g, max_edges, min_calls)
    names = sorted({n for e in edges for n in (e.caller, e.callee)} | ({focus} if focus else set()))
    q = lambda s: '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
    out = [f"digraph {q(g.label or 'services')} {{", f"  rankdir={rankdir};", '  node [shape=box, style="rounded,filled", fillcolor="#f5f7fa", fontname="Helvetica"];']
    for n in names:
        attrs = []
        if n == focus:
            attrs += ['fillcolor="#fff3cd"', 'color="#b8860b"', "penwidth=2"]
        if n in spof:
            attrs.append("shape=hexagon")
        node = g.nodes.get(n)
        label = n + (f"\\nerr {node.error_rate:.0%}" if node and node.error_rate > 0 else "")
        out.append(f"  {q(n)} [label={q(label)}{', ' + ', '.join(attrs) if attrs else ''}];")
    for e in edges:
        width = 1.0 + 3.0 * g.call_share(e)
        color = "#d62728" if (e.error_rate >= error_threshold or e.key in hot) else "#555555"
        label = f"{e.calls} / {e.mean_latency_ms:.1f}ms" + (f" / err {e.error_rate:.0%}" if e.errors else "")
        out.append(f"  {q(e.caller)} -> {q(e.callee)} [label={q(label)}, penwidth={width:.2f}, color={q(color)}];")
    out.append("}")
    return "\n".join(out)
