"""
轻量级 Agent 全链路追踪系统。
将每次 Agent 操作、工具调用和发现记录为结构化 JSON。
"""
import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class TraceSpan:
    """追踪树中的一个 Span 节点。"""
    span_id: str                          # Span 唯一 ID
    name: str                             # 操作名称
    start_time: float                     # 开始时间（Unix 时间戳）
    end_time: float = 0.0                 # 结束时间
    metadata: dict[str, Any] = field(default_factory=dict)  # 附加元数据
    parent_id: str | None = None          # 父 Span ID
    error: str | None = None              # 错误信息
    children: list["TraceSpan"] = field(default_factory=list)  # 子 Span 列表

    @property
    def duration_ms(self) -> float:
        """耗时（毫秒）。"""
        return (self.end_time - self.start_time) * 1000


class Tracer:
    """
    记录 Agent 执行的层级追踪数据。
    一次 Trace = 一次审查会话。Span = 单个 Agent/工具调用。
    """

    def __init__(self, output_dir: Path | None = None):
        self.output_dir = output_dir or Path("data/traces")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._spans: dict[str, TraceSpan] = {}
        self._trace_id: str = ""
        self._root_spans: list[TraceSpan] = []

    def new_trace(self, trace_id: str | None = None) -> str:
        """开始新的追踪。返回 trace_id。"""
        self._trace_id = trace_id or f"trace-{uuid.uuid4().hex[:12]}"
        self._spans = {}
        self._root_spans = []
        return self._trace_id

    def start_span(
        self,
        name: str,
        metadata: dict[str, Any] | None = None,
        parent_id: str | None = None,
    ) -> TraceSpan:
        """开始一个新的 Span。"""
        span = TraceSpan(
            span_id=f"span-{uuid.uuid4().hex[:8]}",
            name=name,
            start_time=time.time(),
            metadata=metadata or {},
            parent_id=parent_id,
        )
        self._spans[span.span_id] = span

        if parent_id and parent_id in self._spans:
            self._spans[parent_id].children.append(span)
        else:
            self._root_spans.append(span)

        return span

    def end_span(
        self,
        span_id: str,
        metadata: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        """结束一个 Span 并记录结果。"""
        span = self._spans.get(span_id)
        if not span:
            return
        span.end_time = time.time()
        if metadata:
            span.metadata.update(metadata)
        if error:
            span.error = error

    def to_dict(self) -> dict[str, Any]:
        """将完整追踪转换为可序列化的字典。"""
        return {
            "trace_id": self._trace_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "total_duration_ms": sum(
                (s.end_time - s.start_time) * 1000
                for s in self._root_spans
                if s.end_time > 0
            ),
            "spans": [self._span_to_dict(s) for s in self._root_spans],
        }

    def _span_to_dict(self, span: TraceSpan) -> dict[str, Any]:
        """递归转换 Span 为字典。"""
        return {
            "span_id": span.span_id,
            "name": span.name,
            "duration_ms": span.duration_ms,
            "metadata": span.metadata,
            "error": span.error,
            "children": [self._span_to_dict(c) for c in span.children],
        }

    def save(self, filepath: Path | None = None) -> Path:
        """将追踪保存为 JSON 文件。返回文件路径。"""
        filepath = filepath or self.output_dir / f"{self._trace_id}.json"
        filepath.write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return filepath

    def summary(self) -> str:
        """返回人类可读的追踪摘要。"""
        total_spans = len(self._spans)
        errors = sum(1 for s in self._spans.values() if s.error)
        total_ms = sum(
            (s.end_time - s.start_time) * 1000
            for s in self._root_spans
            if s.end_time > 0
        )
        return (
            f"追踪 [{self._trace_id}]：{total_spans} 个 Span、"
            f"{errors} 个错误、总耗时 {total_ms:.0f}ms"
        )


# 全局追踪器单例
tracer = Tracer()
