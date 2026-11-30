"""표준 트레이스 내보내기 형식 → Span 목록 (표준 라이브러리만 사용).

  load_otlp_json    OpenTelemetry OTLP/JSON (Collector file exporter, `resourceSpans` 구조)
  load_jaeger_json  Jaeger UI·API 내보내기 (`data[].spans`, `processes`)
  load_spans_file   파일 내용을 보고 위 두 형식 중 맞는 것으로 읽음 (JSON Lines 도 지원)

OTLP 의 traceId/spanId 는 16진수 또는 base64(바이너리 JSON 매핑) 둘 다 받는다. 시각은 나노초 → 마이크로초.
"""
from __future__ import annotations

import base64
import binascii
import json
from typing import Dict, Iterable, Iterator, List, Mapping, Optional

from .topology import Span

OTLP_STATUS_ERROR = 2          # STATUS_CODE_ERROR
_HEX = set("0123456789abcdefABCDEF")


def _id(value: object) -> str:
    """OTLP ID → 소문자 16진수. 16진수가 아니면 base64 로 보고 바꾼다."""
    s = str(value or "")
    if not s:
        return ""
    if all(c in _HEX for c in s):
        return s.lower()
    try:
        return base64.b64decode(s, validate=True).hex()
    except (binascii.Error, ValueError):
        return s


def _attr_value(v: Mapping[str, object]) -> object:
    for k in ("stringValue", "boolValue", "intValue", "doubleValue"):
        if k in v:
            return v[k]
    return None


def _attrs(items: Optional[Iterable[Mapping[str, object]]]) -> Dict[str, object]:
    return {str(a.get("key")): _attr_value(a.get("value") or {}) for a in (items or [])}


def _otlp_spans(doc: Mapping[str, object]) -> Iterator[Span]:
    for rs in doc.get("resourceSpans") or []:
        res = _attrs((rs.get("resource") or {}).get("attributes"))
        service = str(res.get("service.name") or "unknown")
        # 'instrumentationLibrarySpans' 는 OTLP 0.x 시절 이름
        for ss in (rs.get("scopeSpans") or []) + (rs.get("instrumentationLibrarySpans") or []):
            for sp in ss.get("spans") or []:
                start = int(sp.get("startTimeUnixNano") or 0)
                end = int(sp.get("endTimeUnixNano") or start)
                attrs = _attrs(sp.get("attributes"))
                code = (sp.get("status") or {}).get("code", 0)
                error = code in (OTLP_STATUS_ERROR, "STATUS_CODE_ERROR") or attrs.get("error") in (True, "true")
                yield Span(_id(sp.get("traceId")), _id(sp.get("spanId")), _id(sp.get("parentSpanId")) or None,
                           service, str(sp.get("name") or ""), start // 1000, max(end - start, 0) / 1000.0, bool(error))


def load_otlp_json(path: str) -> List[Span]:
    """OTLP/JSON 파일 (객체 하나 또는 줄마다 객체 하나)."""
    return [s for doc in _read_docs(path) for s in _otlp_spans(doc)]


def _jaeger_spans(doc: Mapping[str, object]) -> Iterator[Span]:
    for tr in doc.get("data") or []:
        procs = {pid: str(p.get("serviceName") or "unknown") for pid, p in (tr.get("processes") or {}).items()}
        for sp in tr.get("spans") or []:
            parent = None
            for ref in sp.get("references") or []:
                if ref.get("refType") == "CHILD_OF":
                    parent = str(ref.get("spanID"))
                    break
            tags = {t.get("key"): t.get("value") for t in sp.get("tags") or []}
            status = str(tags.get("otel.status_code") or "").upper()
            http = tags.get("http.status_code")
            error = tags.get("error") in (True, "true") or status == "ERROR" or (isinstance(http, int) and http >= 500)
            service = procs.get(sp.get("processID"), str((sp.get("process") or {}).get("serviceName") or "unknown"))
            yield Span(str(sp.get("traceID")), str(sp.get("spanID")), parent, service, str(sp.get("operationName") or ""),
                       int(sp.get("startTime") or 0), float(sp.get("duration") or 0), bool(error))


def load_jaeger_json(path: str) -> List[Span]:
    """Jaeger 내보내기 JSON."""
    return [s for doc in _read_docs(path) for s in _jaeger_spans(doc)]


def _read_docs(path: str) -> List[Mapping[str, object]]:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        doc = json.loads(text)
        return doc if isinstance(doc, list) else [doc]
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]


def load_spans_file(path: str) -> List[Span]:
    """OTLP/JSON 또는 Jaeger JSON 을 자동 판별해 읽는다."""
    docs = _read_docs(path)
    out: List[Span] = []
    for doc in docs:
        if "resourceSpans" in doc:
            out.extend(_otlp_spans(doc))
        elif "data" in doc:
            out.extend(_jaeger_spans(doc))
        else:
            raise ValueError(f"알 수 없는 트레이스 형식: {path} (resourceSpans 또는 data 키 필요)")
    return out
