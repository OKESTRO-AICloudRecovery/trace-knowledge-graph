import base64
import json
import os

import pytest

from trace_kg import ServiceGraph
from trace_kg.loaders import load_jaeger_json, load_otlp_json, load_spans_file

T0 = 1_700_000_000_000_000_000  # ns


def _otlp_span(tid, sid, parent, name, start_ms, dur_ms, error=False, b64=False):
    enc = (lambda h: base64.b64encode(bytes.fromhex(h)).decode()) if b64 else (lambda h: h)
    sp = {"traceId": enc(tid), "spanId": enc(sid), "name": name,
          "startTimeUnixNano": str(T0 + start_ms * 1_000_000), "endTimeUnixNano": str(T0 + (start_ms + dur_ms) * 1_000_000)}
    if parent:
        sp["parentSpanId"] = enc(parent)
    if error:
        sp["status"] = {"code": 2}
    return sp


def otlp_doc(b64=False):
    tid = "0af7651916cd43dd8448eb211c80319c"
    res = lambda svc, spans: {"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": svc}}]},
                              "scopeSpans": [{"scope": {"name": "x"}, "spans": spans}]}
    return {"resourceSpans": [
        res("frontend", [_otlp_span(tid, "b7ad6b7169203331", None, "GET /cart", 0, 40, b64=b64)]),
        res("cart", [_otlp_span(tid, "00f067aa0ba902b7", "b7ad6b7169203331", "GetCart", 2, 30, b64=b64)]),
        res("redis", [_otlp_span(tid, "53995c3f42cd8ad8", "00f067aa0ba902b7", "GET", 4, 5, error=True, b64=b64)]),
    ]}


@pytest.mark.parametrize("b64", [False, True])
def test_load_otlp_json(tmp_path, b64):
    p = os.path.join(tmp_path, "otlp.json")
    with open(p, "w") as f:
        json.dump(otlp_doc(b64), f)
    spans = load_otlp_json(p)
    assert len(spans) == 3
    redis = next(s for s in spans if s.service == "redis")
    assert redis.error and redis.duration_us == 5000.0 and redis.parent_id == "00f067aa0ba902b7"
    g = ServiceGraph.from_spans(spans)
    assert set(g.edges) == {("frontend", "cart"), ("cart", "redis")}
    assert g.edges[("cart", "redis")].error_rate == 1.0


def test_load_otlp_json_lines(tmp_path):
    p = os.path.join(tmp_path, "otlp.jsonl")
    with open(p, "w") as f:
        f.write(json.dumps(otlp_doc()) + "\n" + json.dumps(otlp_doc()) + "\n")
    assert len(load_otlp_json(p)) == 6


def test_load_jaeger_json_and_autodetect(tmp_path):
    doc = {"data": [{"traceID": "t1", "processes": {"p1": {"serviceName": "frontend"}, "p2": {"serviceName": "checkout"}},
                     "spans": [
                         {"traceID": "t1", "spanID": "a", "operationName": "GET /", "references": [], "startTime": 1, "duration": 900, "processID": "p1"},
                         {"traceID": "t1", "spanID": "b", "operationName": "PlaceOrder", "startTime": 2, "duration": 700, "processID": "p2",
                          "references": [{"refType": "CHILD_OF", "traceID": "t1", "spanID": "a"}],
                          "tags": [{"key": "http.status_code", "type": "int64", "value": 503}]}]}]}
    p = os.path.join(tmp_path, "jaeger.json")
    with open(p, "w") as f:
        json.dump(doc, f)
    spans = load_jaeger_json(p)
    assert [(s.service, s.parent_id, s.error) for s in spans] == [("frontend", None, False), ("checkout", "a", True)]
    assert len(load_spans_file(p)) == 2
    q = os.path.join(tmp_path, "otlp.json")
    with open(q, "w") as f:
        json.dump(otlp_doc(), f)
    assert len(load_spans_file(q)) == 3
    bad = os.path.join(tmp_path, "bad.json")
    with open(bad, "w") as f:
        json.dump({"foo": 1}, f)
    with pytest.raises(ValueError):
        load_spans_file(bad)
