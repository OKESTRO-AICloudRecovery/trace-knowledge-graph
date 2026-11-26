from trace_kg import (ServiceGraph, bottleneck_edges, critical_paths, dependency_scores, downstream, propagation_paths,
                      single_points_of_failure, upstream)

from conftest import make_spans


def graph():
    return ServiceGraph.from_spans(make_spans(), "normal")


def test_upstream_downstream():
    g = graph()
    assert upstream(g, "redis") >= {"cart", "frontend"}
    assert downstream(g, "checkout") >= {"payment", "shipping", "cart", "redis"}


def test_dependency_scores():
    ds = dependency_scores(graph())
    assert ds["redis"].upstream >= 3 and ds["frontend"].fan_in == 0


def test_single_points_of_failure():
    sp = single_points_of_failure(graph())
    assert any(s.service == "checkout" for s in sp), sp


def test_propagation_paths_follow_callers():
    paths = propagation_paths(graph(), "payment", {"checkout->payment": 12.0})
    assert paths and paths[0].path[:2] == ["payment", "checkout"], paths[:2]


def test_critical_and_bottleneck():
    g = graph()
    assert critical_paths(g)[0][1] > 0 and bottleneck_edges(g)[0][1] > 0
