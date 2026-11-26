"""스팬 표(parquet)로 서비스 의존 그래프를 만들고 LLM 입력 텍스트를 출력하는 예제.

    pip install pandas pyarrow
    python examples/from_parquet.py <traces.parquet> [관심 서비스]

열 이름은 RCAEval RE2 형식(traceID, spanID, parentSpanID, serviceName, operationName,
startTime(us), duration(us), statusCode)을 따른다. 다른 형식이면 COLUMNS 만 바꾸면 된다.
"""
from __future__ import annotations

import sys

import pandas as pd

from trace_kg import ServiceGraph, Span, dependency_scores, encode_graph, single_points_of_failure

COLUMNS = {"trace_id": "traceID", "span_id": "spanID", "parent_id": "parentSpanID", "service": "serviceName",
           "operation": "operationName", "start_us": "startTime", "duration_us": "duration", "status": "statusCode"}
OK_STATUS = {0, 200, 201, 204, 302}


def load_spans(path: str):
    c = COLUMNS
    df = pd.read_parquet(path, columns=list(c.values())).dropna(subset=[c["span_id"], c["service"], c["start_us"]])
    parent = df[c["parent_id"]].astype("string").fillna("")
    status = pd.to_numeric(df[c["status"]], errors="coerce").fillna(0).astype("int64")
    op = df[c["operation"]].astype("string").fillna("")
    for i in range(len(df)):
        yield Span(str(df[c["trace_id"]].iat[i]), str(df[c["span_id"]].iat[i]), parent.iat[i] or None,
                   str(df[c["service"]].iat[i]), op.iat[i], int(df[c["start_us"]].iat[i]),
                   float(df[c["duration_us"]].iat[i]), int(status.iat[i]) not in OK_STATUS)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    g = ServiceGraph.from_spans(load_spans(sys.argv[1]), label=sys.argv[1])
    focus = sys.argv[2] if len(sys.argv) > 2 else None
    print("요약:", g.summary())
    top = sorted(dependency_scores(g).values(), key=lambda d: -d.index)[:5]
    print("의존도 상위:", [(d.service, round(d.index, 3)) for d in top])
    print("단일 장애점:", [(s.service, s.blast_radius) for s in single_points_of_failure(g)])
    print()
    print(encode_graph(g, focus=focus, budget=800))
    return 0


if __name__ == "__main__":
    sys.exit(main())
