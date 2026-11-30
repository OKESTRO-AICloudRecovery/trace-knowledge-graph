"""trace_kg: 분산 트레이스 기반 서비스 의존 지식 그래프.

  topology       스팬 → 서비스·호출 관계 그래프, 시간 창별 토폴로지 변경 감지
  dependency     의존도 지수, 단일 장애점(SPOF), 장애 전파 경로, 병목 간선·임계 경로
  graph_encoder  그래프·변경·전파 경로를 토큰 예산 안의 LLM 입력 텍스트로 인코딩
  loaders        OpenTelemetry OTLP/JSON, Jaeger JSON 내보내기 → Span
  render         그래프 그림 내보내기: Mermaid(GitHub·문서에 바로 표시), Graphviz DOT
"""
from .topology import Edge, Node, ServiceGraph, Span, TopologyChange, TopologyMonitor, diff
from .dependency import (DependencyScore, PropagationPath, bottleneck_edges, critical_paths, dependency_scores,
                         downstream, propagation_paths, single_points_of_failure, upstream)
from .graph_encoder import encode_change, encode_graph, encode_paths, estimate_tokens, graph_records
from .loaders import load_jaeger_json, load_otlp_json, load_spans_file
from .render import to_dot, to_mermaid

__version__ = "2.0.0"
