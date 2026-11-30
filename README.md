# trace-knowledge-graph

분산 트레이스에서 **서비스 의존 지식 그래프**를 만들고, 토폴로지 변화·단일 장애점·장애 전파 경로를 계산한 뒤 LLM이 읽을 수 있는 텍스트로 인코딩합니다.

[![CI](https://github.com/OKESTRO-AICloudRecovery/trace-knowledge-graph/actions/workflows/ci.yml/badge.svg)](https://github.com/OKESTRO-AICloudRecovery/trace-knowledge-graph/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)

마이크로서비스 장애를 분석하는 AI 어시스턴트는 "어떤 서비스가 무엇을 부르는지"를 알아야 증상과 원인을 구분할 수 있습니다.
이 패키지는 스팬의 부모/자식 관계로 호출 그래프를 복원하고, 간선마다 호출 수·오류 수·지연 통계를 누적합니다.
그 그래프 위에서 의존도와 위험 지점을 계산하고, 토큰 예산 안에서 중요한 구조부터 프롬프트에 싣습니다. 외부 의존 패키지가 없습니다.

## 기능

| 모듈 | 기능 |
|---|---|
| `topology` | 스팬 → `ServiceGraph`(노드: 스팬 수·오류율·처리 시간, 간선: 호출 수·오류율·평균/표준편차 지연), JSON 저장·복원, 시간 창별 그래프 비교로 서비스 추가/제거·호출 관계 생성/단절·호출 비중·지연·오류율 이동 감지(`TopologyMonitor`) |
| `dependency` | 직접/전이 의존 서비스 수와 의존도 지수, 절단점 기반 단일 장애점(SPOF)과 영향 범위, 원인 후보에서 호출자 방향으로 번지는 장애 전파 경로 점수, 병목 간선, 진입점 기준 임계 경로 |
| `loaders` | OpenTelemetry Collector의 OTLP/JSON(16진수·base64 ID, JSON Lines), Jaeger UI·API 내보내기 JSON → `Span`. `load_spans_file`은 형식을 자동 판별 |
| `graph_encoder` | 관심 서비스의 이웃·경로를 먼저, 나머지 호출 관계는 호출 수 순으로 토큰 예산 안에서 텍스트화. 토폴로지 변경·전파 경로도 같은 형식, 그래프 레코드(JSON) 내보내기 |

## 설치

```bash
pip install git+https://github.com/OKESTRO-AICloudRecovery/trace-knowledge-graph.git
```

## 사용 예

```python
from trace_kg import (ServiceGraph, Span, TopologyMonitor, encode_graph, encode_paths,
                      propagation_paths, single_points_of_failure)

spans = [
    Span("t1", "a", None, "frontend", "GET /cart", 0, 42_000),
    Span("t1", "b", "a", "cart", "GetCart", 1_000, 30_000),
    Span("t1", "c", "b", "redis", "GET", 2_000, 4_000),
]
g = ServiceGraph.from_spans(spans, label="10:00-10:05")

print(single_points_of_failure(g))                       # 끊기면 영향이 큰 서비스
paths = propagation_paths(g, "redis", {"cart->redis": 8.5})
print(encode_paths(paths))                               # redis → cart → frontend ...
print(encode_graph(g, focus="cart", budget=600))         # LLM 프롬프트에 넣을 그래프 텍스트

mon = TopologyMonitor()
mon.update(spans, "w1")                                  # 첫 창은 기준
change = mon.update(spans, "w2")                         # 이후 창마다 변경 이벤트 (변화 없으면 change.is_empty)
```

OpenTelemetry·Jaeger로 내보낸 트레이스 파일은 바로 읽을 수 있습니다.

```python
from trace_kg import ServiceGraph, load_spans_file

g = ServiceGraph.from_spans(load_spans_file("otel-traces.json"))   # OTLP/JSON 또는 Jaeger JSON
```

스팬 표(parquet)에서 바로 그래프를 만드는 예제: [`examples/from_parquet.py`](examples/from_parquet.py)

```bash
pip install pandas pyarrow
python examples/from_parquet.py traces.parquet checkoutservice
```

RCAEval RE2 Online Boutique 케이스 하나(스팬 39만 개)를 읽으면 서비스 7개, 호출 관계 9개 그래프가 만들어지며 약 6초 걸립니다.

## 테스트

```bash
pip install -e ".[dev]"
pytest -q
```

## 관련 저장소

- [MSO-RCA](https://github.com/OKESTRO-AICloudRecovery/MSO-RCA) — 메트릭·로그·트레이스 융합 근본원인 분석 (호출 그래프 입력을 공유)
- [incident-retriever](https://github.com/OKESTRO-AICloudRecovery/incident-retriever) — 유사 인시던트 하이브리드 검색
- [rca-reasoning](https://github.com/OKESTRO-AICloudRecovery/rca-reasoning) — LLM 근본원인 추론 프롬프트 (그래프 텍스트를 의존 관계 절로 사용)

## 라이선스

[Apache License 2.0](LICENSE)

## 사사

이 소프트웨어는 2025년도 정부(과학기술정보통신부)의 재원으로 정보통신기획평가원의 지원을 받아 수행된 연구의 결과물입니다.
(RS-2025-25441560, 클라우드 장애극복을 위한 AI 어시스턴트 기반 운영·관리 자동화 기술개발)

---

**English.** Builds a service dependency knowledge graph from distributed-tracing spans (OpenTelemetry-style trace/span/parent ids), detects topology changes between time windows, computes dependency indices, single points of failure, failure-propagation paths and critical paths, and encodes the graph into token-budgeted text for LLM prompts. Pure Python, no dependencies.
