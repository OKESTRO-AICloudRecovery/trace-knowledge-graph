import os

from trace_kg import ServiceGraph, TopologyMonitor, diff

from conftest import make_spans


def test_graph_from_spans():
    g = ServiceGraph.from_spans(make_spans(), "normal")
    assert len(g.nodes) == 7 and ("frontend", "checkout") in g.edges, g.summary()
    assert g.entry_points() == ["frontend"]
    assert set(g.leaves()) == {"catalog", "payment", "redis", "shipping"}
    e = g.edges[("frontend", "checkout")]
    assert e.calls > 0 and 0 < g.call_share(e) <= 1


def test_save_and_load(tmp_path):
    g = ServiceGraph.from_spans(make_spans(), "normal")
    p = os.path.join(tmp_path, "g.json")
    g.save(p)
    g2 = ServiceGraph.load(p)
    assert g2.edges[("frontend", "checkout")].calls == g.edges[("frontend", "checkout")].calls
    assert g2.summary() == g.summary()


def test_diff_detects_removed_edge_and_latency_shift():
    before = ServiceGraph.from_spans(make_spans(1), "w1")
    after = ServiceGraph.from_spans(make_spans(2, slow_edge=("checkout", "payment"), drop=("checkout", "shipping")), "w2")
    ch = diff(before, after)
    assert ("checkout", "shipping") in ch.removed_edges
    assert any(e == ("checkout", "payment") for e, *_ in ch.latency_shifts), ch.to_dict()


def test_monitor_reports_change_after_first_window():
    mon = TopologyMonitor(min_calls=3)
    assert mon.update(make_spans(1), "w1") is None
    ch = mon.update(make_spans(2, slow_edge=("checkout", "payment"), drop=("checkout", "shipping")), "w2")
    assert ch is not None and not ch.is_empty
