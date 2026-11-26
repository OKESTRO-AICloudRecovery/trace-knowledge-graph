"""테스트용 합성 스팬: frontend 진입점에서 checkout·catalog·cart 로 이어지는 7개 서비스 구조."""
from __future__ import annotations

import random

from trace_kg import Span

TOPOLOGY = {"frontend": ["checkout", "catalog", "cart"], "checkout": ["payment", "shipping", "cart"],
            "cart": ["redis"], "catalog": [], "payment": [], "shipping": [], "redis": []}


def make_spans(seed=0, n_traces=200, slow_edge=None, drop=None):
    """slow_edge=(caller, callee) 는 그 호출을 6배 느리게, drop=(caller, callee) 는 그 호출을 없앤다."""
    rng = random.Random(seed)
    topo = {k: list(v) for k, v in TOPOLOGY.items()}
    if drop:
        topo[drop[0]] = [c for c in topo[drop[0]] if c != drop[1]]
    spans = []
    t0 = 1_700_000_000_000_000
    for i in range(n_traces):
        tid = f"t{i}"

        def rec(svc, parent, depth):
            sid = f"{tid}-{len(spans)}"
            lat = rng.uniform(5, 30) * 1000 * (1 + depth)
            if slow_edge and parent and parent[1] == slow_edge[0] and svc == slow_edge[1]:
                lat *= 6
            err = rng.random() < (0.2 if slow_edge and svc == slow_edge[1] else 0.01)
            spans.append(Span(tid, sid, parent[0] if parent else None, svc, f"{svc}/op", t0 + i * 1000, lat, err))
            for c in topo[svc]:
                if rng.random() < 0.9:
                    rec(c, (sid, svc), depth + 1)

        rec("frontend", None, 0)
    return spans
