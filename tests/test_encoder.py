from trace_kg import (ServiceGraph, TopologyMonitor, encode_change, encode_graph, encode_paths, estimate_tokens,
                      graph_records, propagation_paths)

from conftest import make_spans


def test_encode_graph_respects_budget_and_focus():
    g = ServiceGraph.from_spans(make_spans(), "normal")
    text = encode_graph(g, focus="payment", budget=400, scores={"payment": 3.2, "checkout": 1.1})
    assert "payment" in text and "[관심 서비스]" in text
    assert estimate_tokens(text) <= 400


def test_encode_change_and_paths():
    mon = TopologyMonitor(min_calls=3)
    mon.update(make_spans(1), "w1")
    ch = mon.update(make_spans(2, slow_edge=("checkout", "payment"), drop=("checkout", "shipping")), "w2")
    assert "지연 변화" in encode_change(ch)
    g = ServiceGraph.from_spans(make_spans(), "normal")
    assert "전파 경로" in encode_paths(propagation_paths(g, "payment", {"checkout->payment": 12.0}))


def test_graph_records_one_per_edge():
    g = ServiceGraph.from_spans(make_spans(), "normal")
    recs = graph_records(g)
    assert len(recs) == len(g.edges)
