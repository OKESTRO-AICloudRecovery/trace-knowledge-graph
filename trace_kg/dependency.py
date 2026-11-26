"""서비스 의존도 산출, 단일 장애점(SPOF) 탐지 및 장애 전파 경로 예측 모듈.

의존 지식 그래프(ServiceGraph) 위에서
  - 서비스별 의존도 지표 (직접/전이 의존 서비스 수, 호출 가중 진입 차수, 의존도 지수)
  - 단일 장애점: 호출 그래프의 절단점(articulation point)과 영향 범위(blast radius)
  - 장애 전파 경로: 원인 후보에서 호출자 방향으로 증상이 번지는 경로를 호출 비중·구간 이상도로 점수화
  - 병목 간선과 진입점 기준 임계 경로(누적 지연 최대)
를 계산한다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from .topology import Edge, ServiceGraph


@dataclass
class DependencyScore:
    service: str
    fan_in: int
    fan_out: int
    weighted_in: int        # 들어오는 호출 수 합
    upstream: int           # 이 서비스에 (전이적으로) 의존하는 서비스 수
    downstream: int         # 이 서비스가 (전이적으로) 의존하는 서비스 수
    index: float            # 의존도 지수 = log1p(weighted_in) × (1 + upstream)


@dataclass
class SPOF:
    service: str
    blast_radius: int
    articulation: bool
    reason: str


@dataclass
class PropagationPath:
    path: List[str]          # 원인 → 호출자 → … (증상이 번지는 순서)
    score: float
    edge_scores: List[float] = field(default_factory=list)


def upstream(g: ServiceGraph, node: str) -> Set[str]:
    """node 에 전이적으로 의존하는 서비스(호출자 방향)."""
    seen, stack = set(), [node]
    while stack:
        v = stack.pop()
        for c in g.callers(v):
            if c not in seen and c != node:
                seen.add(c)
                stack.append(c)
    return seen


def downstream(g: ServiceGraph, node: str) -> Set[str]:
    """node 가 전이적으로 의존하는 서비스(피호출자 방향)."""
    seen, stack = set(), [node]
    while stack:
        v = stack.pop()
        for c in g.callees(v):
            if c not in seen and c != node:
                seen.add(c)
                stack.append(c)
    return seen


def dependency_scores(g: ServiceGraph) -> Dict[str, DependencyScore]:
    out = {}
    for name in g.nodes:
        ins, outs = g.in_edges(name), g.out_edges(name)
        up, down = upstream(g, name), downstream(g, name)
        w_in = sum(e.calls for e in ins)
        out[name] = DependencyScore(name, len(ins), len(outs), w_in, len(up), len(down),
                                    round(math.log1p(w_in) * (1 + len(up)), 4))
    return out


def articulation_points(g: ServiceGraph) -> Set[str]:
    """호출 관계를 무향 그래프로 보고 절단점을 구한다 (반복형 DFS)."""
    adj: Dict[str, Set[str]] = {n: set() for n in g.nodes}
    for a, b in g.edges:
        adj[a].add(b)
        adj[b].add(a)
    disc: Dict[str, int] = {}
    low: Dict[str, int] = {}
    parent: Dict[str, Optional[str]] = {}
    points: Set[str] = set()
    t = 0
    for root in adj:
        if root in disc:
            continue
        disc[root] = low[root] = t
        t += 1
        parent[root] = None
        children = 0
        stack = [(root, iter(adj[root]))]
        while stack:
            v, it = stack[-1]
            advanced = False
            for w in it:
                if w not in disc:
                    parent[w] = v
                    disc[w] = low[w] = t
                    t += 1
                    if v == root:
                        children += 1
                    stack.append((w, iter(adj[w])))
                    advanced = True
                    break
                elif w != parent[v]:
                    low[v] = min(low[v], disc[w])
            if advanced:
                continue
            stack.pop()
            if stack:
                p = stack[-1][0]
                low[p] = min(low[p], low[v])
                if parent[v] == p and p != root and low[v] >= disc[p]:
                    points.add(p)
        if children > 1:
            points.add(root)
    return points


def single_points_of_failure(g: ServiceGraph, min_blast: int = 2) -> List[SPOF]:
    """영향 범위(upstream 수)가 큰 서비스와 절단점 서비스를 단일 장애점 후보로 돌려준다."""
    arts = articulation_points(g)
    out = []
    for name in g.nodes:
        blast = len(upstream(g, name))
        if name in arts or blast >= min_blast:
            reason = []
            if name in arts:
                reason.append("호출 그래프 절단점")
            if blast >= min_blast:
                reason.append(f"의존 서비스 {blast}개")
            out.append(SPOF(name, blast, name in arts, ", ".join(reason)))
    out.sort(key=lambda s: (-int(s.articulation), -s.blast_radius, s.service))
    return out


def propagation_paths(g: ServiceGraph, origin: str, edge_anomaly: Optional[Dict[str, float]] = None,
                      max_depth: int = 5, top: int = 10, tau: float = 3.0) -> List[PropagationPath]:
    """원인 후보 origin 에서 호출자 방향으로 증상이 번지는 경로를 점수순으로 예측한다.

    간선 점수 = 호출자의 외부 호출 중 이 간선 비중 × (호출 구간 이상도 z가 있으면 1 − exp(−z/τ), 없으면 1)
    경로 점수 = 간선 점수의 곱 (길수록 작아짐)
    """
    edge_anomaly = edge_anomaly or {}
    results: List[PropagationPath] = []

    def edge_score(e: Edge) -> float:
        s = g.call_share(e)
        z = edge_anomaly.get(f"{e.caller}->{e.callee}")
        if z is not None:
            s *= 1.0 - math.exp(-max(z, 0.0) / tau)
        return s

    stack: List[Tuple[List[str], float, List[float]]] = [([origin], 1.0, [])]
    while stack:
        path, score, es = stack.pop()
        if len(path) > 1:
            results.append(PropagationPath(list(path), round(score, 6), list(es)))
        if len(path) > max_depth:
            continue
        for e in g.in_edges(path[-1]):
            if e.caller in path:
                continue
            s = edge_score(e)
            if s <= 0:
                continue
            stack.append((path + [e.caller], score * s, es + [round(s, 4)]))
    results.sort(key=lambda p: -p.score)
    return results[:top]


def bottleneck_edges(g: ServiceGraph, top: int = 5) -> List[Tuple[Edge, float]]:
    """호출 수 × 평균 지연이 큰 간선 (총 대기 시간 기여가 큰 호출 구간)."""
    scored = [(e, e.calls * e.mean_latency_ms) for e in g.edges.values()]
    scored.sort(key=lambda x: -x[1])
    return scored[:top]


def critical_paths(g: ServiceGraph, entry: Optional[str] = None, top: int = 5, max_depth: int = 8) -> List[Tuple[List[str], float]]:
    """진입점에서 시작하는 경로 중 누적 평균 지연(ms)이 큰 경로."""
    entries = [entry] if entry else g.entry_points()
    out: List[Tuple[List[str], float]] = []
    for s in entries:
        stack: List[Tuple[List[str], float]] = [([s], 0.0)]
        while stack:
            path, lat = stack.pop()
            ext = False
            if len(path) <= max_depth:
                for e in g.out_edges(path[-1]):
                    if e.callee in path:
                        continue
                    stack.append((path + [e.callee], lat + e.mean_latency_ms))
                    ext = True
            if not ext and len(path) > 1:
                out.append((path, round(lat, 3)))
    out.sort(key=lambda x: -x[1])
    return out[:top]
