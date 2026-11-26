"""지식 그래프의 LLM 입력 시퀀스 인코딩 모듈.

서비스 의존 지식 그래프를 LLM이 읽을 수 있는 구조화된 텍스트 시퀀스로 바꾼다. 관심 서비스(focus)의
이웃·경로를 먼저 싣고, 호출 관계는 호출 수가 많은 순으로 실어 토큰 예산 안에서 중요한 구조부터 전달한다.
토폴로지 변경 이벤트와 전파 경로도 같은 형식으로 인코딩한다.
"""
from __future__ import annotations

import math
import re
from typing import Dict, Iterable, List, Optional, Sequence

from .dependency import PropagationPath
from .topology import ServiceGraph, TopologyChange

_WORD = re.compile(r"[A-Za-z0-9_./:+-]+")
_CJK = re.compile(r"[ㄱ-ㆎ가-힣一-鿿぀-ヿ]")


def estimate_tokens(text: str) -> int:
    """대략적인 토큰 수 추정: 영문 단어·기호 1.3 토큰, 한글·한자 1글자 1 토큰."""
    words = len(_WORD.findall(text))
    cjk = len(_CJK.findall(text))
    punct = len(re.findall(r"[^\w\s]", text))
    return int(math.ceil(words * 1.3 + cjk + punct * 0.5))


def _edge_line(g: ServiceGraph, e, lang: str) -> str:
    share = g.call_share(e)
    if lang == "ko":
        s = f"{e.caller} → {e.callee}: 호출 {e.calls}회(비중 {share:.0%}), 평균 지연 {e.mean_latency_ms:.1f}ms"
        if e.errors:
            s += f", 오류율 {e.error_rate:.1%}"
    else:
        s = f"{e.caller} -> {e.callee}: {e.calls} calls ({share:.0%} of caller), mean latency {e.mean_latency_ms:.1f} ms"
        if e.errors:
            s += f", error rate {e.error_rate:.1%}"
    return s


def _paths_to(g: ServiceGraph, focus: str, max_depth: int = 6, limit: int = 3) -> List[List[str]]:
    out: List[List[str]] = []
    for entry in g.entry_points():
        stack = [[entry]]
        while stack and len(out) < limit:
            path = stack.pop()
            if path[-1] == focus:
                out.append(path)
                continue
            if len(path) >= max_depth:
                continue
            for c in g.callees(path[-1]):
                if c not in path:
                    stack.append(path + [c])
    return out


def encode_graph(g: ServiceGraph, focus: Optional[str] = None, budget: int = 1200, lang: str = "ko",
                 scores: Optional[Dict[str, float]] = None) -> str:
    """그래프 → 토큰 예산 안의 구조화 텍스트. 우선순위: 요약 → 관심 서비스 이웃 → 경로 → 호출 관계 전체."""
    ko = lang == "ko"
    blocks: List[List[str]] = []
    n_e = len(g.edges)
    entries = ", ".join(g.entry_points()) or "-"
    head = [f"[서비스 의존 그래프] 서비스 {len(g.nodes)}개, 호출 관계 {n_e}개, 진입점: {entries}" if ko
            else f"[Service dependency graph] {len(g.nodes)} services, {n_e} call edges, entry points: {entries}"]
    blocks.append(head)

    if focus and focus in g.nodes:
        n = g.nodes[focus]
        lines = [f"[관심 서비스] {focus}: 스팬 {n.spans}개, 오류율 {n.error_rate:.1%}, 평균 처리 {n.mean_duration_ms:.1f}ms" if ko
                 else f"[Focus service] {focus}: {n.spans} spans, error rate {n.error_rate:.1%}, mean duration {n.mean_duration_ms:.1f} ms"]
        if scores and focus in scores:
            lines[0] += f", 이상 점수 {scores[focus]:.2f}" if ko else f", anomaly score {scores[focus]:.2f}"
        lines += [("  호출자: " if ko else "  callers: ") + (", ".join(g.callers(focus)) or "-"),
                  ("  피호출자: " if ko else "  callees: ") + (", ".join(g.callees(focus)) or "-")]
        for e in sorted(g.in_edges(focus) + g.out_edges(focus), key=lambda x: -x.calls):
            lines.append("  " + _edge_line(g, e, lang))
        blocks.append(lines)
        paths = _paths_to(g, focus)
        if paths:
            blocks.append([("[진입점 → 관심 서비스 경로]" if ko else "[Entry → focus paths]")] +
                          ["  " + " → ".join(p) for p in paths])

    rest = sorted(g.edges.values(), key=lambda x: -x.calls)
    if focus:
        rest = [e for e in rest if focus not in (e.caller, e.callee)]
    if rest:
        blocks.append([("[호출 관계 (호출 수 순)]" if ko else "[Call edges by volume]")] + ["  " + _edge_line(g, e, lang) for e in rest])

    if scores:
        top = sorted(scores.items(), key=lambda kv: -kv[1])[:5]
        blocks.append([("[이상 점수 상위 서비스]" if ko else "[Top anomalous services]")] +
                      [f"  {s}: {v:.2f}" for s, v in top])

    out: List[str] = []
    used = 0
    for b in blocks:
        for line in b:
            t = estimate_tokens(line)
            if used + t > budget:
                out.append("  …" if ko else "  ...")
                return "\n".join(out)
            out.append(line)
            used += t
        out.append("")
    return "\n".join(out).rstrip()


def encode_change(ch: TopologyChange, lang: str = "ko") -> str:
    ko = lang == "ko"
    lines = [("[토폴로지 변경]" if ko else "[Topology change]")]
    if ch.added_services:
        lines.append(("  추가된 서비스: " if ko else "  added services: ") + ", ".join(ch.added_services))
    if ch.removed_services:
        lines.append(("  사라진 서비스: " if ko else "  removed services: ") + ", ".join(ch.removed_services))
    for a, b in ch.added_edges:
        lines.append(f"  새 호출 관계: {a} → {b}" if ko else f"  new edge: {a} -> {b}")
    for a, b in ch.removed_edges:
        lines.append(f"  끊긴 호출 관계: {a} → {b}" if ko else f"  dropped edge: {a} -> {b}")
    for (a, b), x, y in ch.share_shifts:
        lines.append(f"  호출 비중 변화: {a} → {b} {x:.0%} → {y:.0%}" if ko else f"  call share shift: {a} -> {b} {x:.0%} -> {y:.0%}")
    for (a, b), x, y in ch.latency_shifts:
        lines.append(f"  지연 변화: {a} → {b} {x:.1f}ms → {y:.1f}ms" if ko else f"  latency shift: {a} -> {b} {x:.1f} -> {y:.1f} ms")
    for (a, b), x, y in ch.error_shifts:
        lines.append(f"  오류율 변화: {a} → {b} {x:.1%} → {y:.1%}" if ko else f"  error-rate shift: {a} -> {b} {x:.1%} -> {y:.1%}")
    if len(lines) == 1:
        lines.append("  변화 없음" if ko else "  no change")
    return "\n".join(lines)


def encode_paths(paths: Sequence[PropagationPath], lang: str = "ko", limit: int = 5) -> str:
    ko = lang == "ko"
    lines = [("[예상 장애 전파 경로 (원인 → 영향)]" if ko else "[Predicted propagation paths (cause -> impact)]")]
    for p in list(paths)[:limit]:
        lines.append(f"  {' → '.join(p.path)}  (점수 {p.score:.3f})" if ko else f"  {' -> '.join(p.path)}  (score {p.score:.3f})")
    return "\n".join(lines)


def graph_records(g: ServiceGraph) -> List[Dict[str, object]]:
    """그래프를 (주어, 관계, 목적어, 속성) 레코드 목록으로 — 지식 그래프 저장·검색용."""
    recs: List[Dict[str, object]] = []
    for e in g.edges.values():
        recs.append({"subject": e.caller, "relation": "calls", "object": e.callee,
                     "calls": e.calls, "share": round(g.call_share(e), 4),
                     "mean_latency_ms": round(e.mean_latency_ms, 3), "error_rate": round(e.error_rate, 4)})
    return recs
