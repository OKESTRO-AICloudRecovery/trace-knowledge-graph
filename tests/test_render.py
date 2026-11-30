from trace_kg import ServiceGraph, propagation_paths
from trace_kg.render import to_dot, to_mermaid

from conftest import make_spans


def graph():
    return ServiceGraph.from_spans(make_spans(2, slow_edge=("checkout", "payment")), "w2")


def test_mermaid_has_nodes_edges_and_styles():
    g = graph()
    paths = propagation_paths(g, "payment", {"checkout->payment": 12.0})
    m = to_mermaid(g, focus="payment", paths=paths)
    assert m.startswith("flowchart LR")
    assert '(["payment' in m                      # 관심 서비스 모양
    assert "checkout" in m and "회 ·" in m
    assert "linkStyle" in m and "style payment" in m
    assert m.count("-->") + m.count("==>") == len(g.edges)


def test_mermaid_edge_limit_and_safe_ids():
    g = ServiceGraph()
    g.add_edge("front-end.v2", "cart svc", calls=10, latency_us=2000)
    g.add_edge("front-end.v2", "redis", calls=1, latency_us=500)
    m = to_mermaid(g, max_edges=1)
    assert "front_end_v2" in m and "cart_svc" in m and "redis" not in m


def test_dot_output():
    g = graph()
    d = to_dot(g, focus="payment", highlight=[("checkout", "payment")])
    assert d.startswith('digraph "w2" {') and d.rstrip().endswith("}")
    assert '"checkout" -> "payment"' in d and 'color="#d62728"' in d
    assert d.count("->") == len(g.edges)
