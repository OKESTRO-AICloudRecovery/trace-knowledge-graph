"""트레이스 기반 서비스 의존 지식 그래프 생성 및 토폴로지 변경 감지 모듈.

분산 트레이싱 스팬(OpenTelemetry 형식의 traceId/spanId/parentSpanId/service)으로부터 서비스(노드)와
호출 관계(간선)를 복원해 지식 그래프를 만든다. 간선에는 호출 수·오류 수·지연 통계가 누적되므로 시간 창마다
만든 그래프를 비교하면 서비스 추가/제거, 호출 관계 변화, 호출 비중·지연·오류율 이동을 감지할 수 있다.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple


@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_id: Optional[str]
    service: str
    operation: str = ""
    start_us: int = 0
    duration_us: float = 0.0
    error: bool = False


@dataclass
class Node:
    name: str
    spans: int = 0
    errors: int = 0
    duration_sum: float = 0.0
    operations: Dict[str, int] = field(default_factory=dict)

    @property
    def error_rate(self) -> float:
        return self.errors / self.spans if self.spans else 0.0

    @property
    def mean_duration_ms(self) -> float:
        return self.duration_sum / self.spans / 1000.0 if self.spans else 0.0


@dataclass
class Edge:
    caller: str
    callee: str
    calls: int = 0
    errors: int = 0
    lat_sum: float = 0.0
    lat_sq: float = 0.0

    @property
    def mean_latency_ms(self) -> float:
        return self.lat_sum / self.calls / 1000.0 if self.calls else 0.0

    @property
    def std_latency_ms(self) -> float:
        if self.calls < 2:
            return 0.0
        m = self.lat_sum / self.calls
        return math.sqrt(max(self.lat_sq / self.calls - m * m, 0.0)) / 1000.0

    @property
    def error_rate(self) -> float:
        return self.errors / self.calls if self.calls else 0.0

    @property
    def key(self) -> Tuple[str, str]:
        return (self.caller, self.callee)


class ServiceGraph:
    """서비스 노드와 호출 간선으로 이루어진 의존 지식 그래프."""

    def __init__(self, label: str = ""):
        self.label = label
        self.nodes: Dict[str, Node] = {}
        self.edges: Dict[Tuple[str, str], Edge] = {}
        self.built_at = time.time()
        self.span_count = 0

    # ----------------------------------------------------------------- 구축
    @classmethod
    def from_spans(cls, spans: Iterable[Span], label: str = "") -> "ServiceGraph":
        g = cls(label)
        g.add_spans(spans)
        return g

    def add_spans(self, spans: Iterable[Span]) -> None:
        spans = list(spans)
        by_id = {(s.trace_id, s.span_id): s for s in spans}
        for s in spans:
            n = self.nodes.setdefault(s.service, Node(s.service))
            n.spans += 1
            n.errors += int(s.error)
            n.duration_sum += s.duration_us
            if s.operation:
                n.operations[s.operation] = n.operations.get(s.operation, 0) + 1
            self.span_count += 1
            if not s.parent_id:
                continue
            p = by_id.get((s.trace_id, s.parent_id))
            if p is None or p.service == s.service:
                continue
            e = self.edges.setdefault((p.service, s.service), Edge(p.service, s.service))
            e.calls += 1
            e.errors += int(s.error)
            e.lat_sum += s.duration_us
            e.lat_sq += s.duration_us * s.duration_us

    def add_edge(self, caller: str, callee: str, calls: int = 1, errors: int = 0, latency_us: float = 0.0) -> Edge:
        """집계된 호출 통계로 간선을 바로 추가한다 (트레이스 특징 모듈의 edges 입력용)."""
        self.nodes.setdefault(caller, Node(caller))
        self.nodes.setdefault(callee, Node(callee))
        e = self.edges.setdefault((caller, callee), Edge(caller, callee))
        e.calls += calls
        e.errors += errors
        e.lat_sum += latency_us * calls
        e.lat_sq += latency_us * latency_us * calls
        return e

    # ----------------------------------------------------------------- 조회
    def out_edges(self, name: str) -> List[Edge]:
        return [e for e in self.edges.values() if e.caller == name]

    def in_edges(self, name: str) -> List[Edge]:
        return [e for e in self.edges.values() if e.callee == name]

    def callees(self, name: str) -> List[str]:
        return [e.callee for e in self.out_edges(name)]

    def callers(self, name: str) -> List[str]:
        return [e.caller for e in self.in_edges(name)]

    def entry_points(self) -> List[str]:
        return sorted(n for n in self.nodes if not self.in_edges(n) and self.out_edges(n))

    def leaves(self) -> List[str]:
        return sorted(n for n in self.nodes if not self.out_edges(n))

    def call_share(self, e: Edge) -> float:
        """호출자의 전체 외부 호출 중 이 간선이 차지하는 비중."""
        total = sum(x.calls for x in self.out_edges(e.caller))
        return e.calls / total if total else 0.0

    def summary(self) -> Dict[str, object]:
        return {"label": self.label, "services": len(self.nodes), "edges": len(self.edges), "spans": self.span_count,
                "entry_points": self.entry_points(), "leaves": self.leaves()}

    # ----------------------------------------------------------------- 직렬화
    def to_dict(self) -> Dict[str, object]:
        return {
            "label": self.label, "built_at": self.built_at, "span_count": self.span_count,
            "nodes": [{"name": n.name, "spans": n.spans, "errors": n.errors, "duration_sum": n.duration_sum,
                       "operations": n.operations} for n in self.nodes.values()],
            "edges": [{"caller": e.caller, "callee": e.callee, "calls": e.calls, "errors": e.errors,
                       "lat_sum": e.lat_sum, "lat_sq": e.lat_sq} for e in self.edges.values()],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, object]) -> "ServiceGraph":
        g = cls(str(d.get("label", "")))
        g.built_at = float(d.get("built_at", time.time()))
        g.span_count = int(d.get("span_count", 0))
        for n in d.get("nodes", []):
            g.nodes[n["name"]] = Node(n["name"], n["spans"], n["errors"], n["duration_sum"], dict(n.get("operations", {})))
        for e in d.get("edges", []):
            g.edges[(e["caller"], e["callee"])] = Edge(e["caller"], e["callee"], e["calls"], e["errors"], e["lat_sum"], e["lat_sq"])
        return g

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=1)

    @classmethod
    def load(cls, path: str) -> "ServiceGraph":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))


# --------------------------------------------------------------------------- 토폴로지 변경 감지
@dataclass
class TopologyChange:
    at: float
    added_services: List[str] = field(default_factory=list)
    removed_services: List[str] = field(default_factory=list)
    added_edges: List[Tuple[str, str]] = field(default_factory=list)
    removed_edges: List[Tuple[str, str]] = field(default_factory=list)
    share_shifts: List[Tuple[Tuple[str, str], float, float]] = field(default_factory=list)    # (간선, 이전 비중, 현재 비중)
    latency_shifts: List[Tuple[Tuple[str, str], float, float]] = field(default_factory=list)  # (간선, 이전 ms, 현재 ms)
    error_shifts: List[Tuple[Tuple[str, str], float, float]] = field(default_factory=list)    # (간선, 이전 오류율, 현재 오류율)

    @property
    def is_empty(self) -> bool:
        return not (self.added_services or self.removed_services or self.added_edges or self.removed_edges
                    or self.share_shifts or self.latency_shifts or self.error_shifts)

    def to_dict(self) -> Dict[str, object]:
        return {"at": self.at, "added_services": self.added_services, "removed_services": self.removed_services,
                "added_edges": [list(e) for e in self.added_edges], "removed_edges": [list(e) for e in self.removed_edges],
                "share_shifts": [[list(e), a, b] for e, a, b in self.share_shifts],
                "latency_shifts": [[list(e), a, b] for e, a, b in self.latency_shifts],
                "error_shifts": [[list(e), a, b] for e, a, b in self.error_shifts]}


def diff(prev: ServiceGraph, cur: ServiceGraph, share_tol: float = 0.3, latency_ratio: float = 2.0,
         error_tol: float = 0.05, min_calls: int = 5, at: Optional[float] = None) -> TopologyChange:
    """두 시간 창의 그래프를 비교해 구조 변화와 호출 비중·지연·오류율 이동을 찾는다."""
    ch = TopologyChange(at if at is not None else cur.built_at)
    ch.added_services = sorted(set(cur.nodes) - set(prev.nodes))
    ch.removed_services = sorted(set(prev.nodes) - set(cur.nodes))
    ch.added_edges = sorted(set(cur.edges) - set(prev.edges))
    ch.removed_edges = sorted(set(prev.edges) - set(cur.edges))
    for key in sorted(set(prev.edges) & set(cur.edges)):
        a, b = prev.edges[key], cur.edges[key]
        if a.calls < min_calls or b.calls < min_calls:
            continue
        sa, sb = prev.call_share(a), cur.call_share(b)
        if abs(sb - sa) >= share_tol * max(sa, 1e-9):
            ch.share_shifts.append((key, round(sa, 4), round(sb, 4)))
        la, lb = a.mean_latency_ms, b.mean_latency_ms
        if la > 0 and (lb / la >= latency_ratio or la / max(lb, 1e-9) >= latency_ratio):
            ch.latency_shifts.append((key, round(la, 3), round(lb, 3)))
        ea, eb = a.error_rate, b.error_rate
        if abs(eb - ea) >= error_tol:
            ch.error_shifts.append((key, round(ea, 4), round(eb, 4)))
    return ch


class TopologyMonitor:
    """시간 창 단위로 스팬을 받아 그래프를 갱신하고 변경 이벤트를 기록한다."""

    def __init__(self, share_tol: float = 0.3, latency_ratio: float = 2.0, error_tol: float = 0.05, min_calls: int = 5):
        self.params = dict(share_tol=share_tol, latency_ratio=latency_ratio, error_tol=error_tol, min_calls=min_calls)
        self.current: Optional[ServiceGraph] = None
        self.history: List[TopologyChange] = []

    def update(self, spans: Iterable[Span], label: str = "", at: Optional[float] = None) -> Optional[TopologyChange]:
        g = ServiceGraph.from_spans(spans, label)
        if at is not None:
            g.built_at = at
        change = None
        if self.current is not None:
            change = diff(self.current, g, at=at, **self.params)
            if not change.is_empty:
                self.history.append(change)
        self.current = g
        return change
