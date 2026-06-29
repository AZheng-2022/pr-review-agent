"""
Agent 基类。
提供工具调用循环和结构化 JSON 输出支持。
所有专业审查 Agent 均继承此类。
"""
import json
import uuid
from typing import Any

from src.llm import LLMClient
from src.tools.registry import ToolRegistry, tool_registry
from src.tracing.tracer import TraceSpan, tracer


class BaseAgent:
    """
    所有审查 Agent 的基类。
    提供：LLM 访问、工具调用循环、结构化 JSON 提取。
    """

    role: str = "base"
    system_prompt: str = "你是一个有帮助的助手。"

    def __init__(
        self,
        name: str,
        tools: ToolRegistry | None = None,
        provider: str | None = None,
        model: str | None = None,
    ):
        self.name = name
        self.llm = LLMClient(provider=provider, model=model)
        self.tools = tools or tool_registry

    def _tool_handler(self, tool_name: str, args: dict[str, Any]) -> str:
        """桥接到工具注册中心的执行方法。"""
        return self.tools.execute(tool_name, args)

    def run(
        self,
        user_message: str,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        max_rounds: int = 8,
        trace_parent: TraceSpan | None = None,
    ) -> str:
        """
        运行 Agent，含工具调用循环。
        返回最终文本响应。
        """
        span = tracer.start_span(
            name=f"agent:{self.name}",
            metadata={"role": self.role, "message": user_message[:500]},
            parent_id=trace_parent.span_id if trace_parent else None,
        )

        try:
            result = self.llm.chat_with_tools(
                system=self.system_prompt,
                user_message=user_message,
                tools=self.tools.get_anthropic_tools(),
                tool_handler=self._tool_handler,
                max_rounds=max_rounds,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            tracer.end_span(span.span_id, metadata={"output_length": len(result)})
            return result
        except Exception as e:
            tracer.end_span(span.span_id, error=str(e))
            raise

    def run_structured(
        self,
        user_message: str,
        output_format: str,
        temperature: float = 0.1,
        trace_parent: TraceSpan | None = None,
    ) -> dict[str, Any]:
        """
        运行 Agent 并解析结构化 JSON 输出。
        output_format 描述期望的 JSON 形状。
        """
        full_prompt = (
            f"{user_message}\n\n"
            f"重要：只返回合法的 JSON 对象。"
            f"格式：{output_format}\n"
            f"不要包含 markdown 代码块或任何其他文本。"
        )

        span = tracer.start_span(
            name=f"agent:{self.name}",
            metadata={"role": self.role, "structured": True},
            parent_id=trace_parent.span_id if trace_parent else None,
        )

        try:
            result = self.llm.extract_json(
                system=self.system_prompt,
                user_message=full_prompt,
                temperature=temperature,
            )
            tracer.end_span(span.span_id, metadata={"keys": list(result.keys())})
            return result
        except json.JSONDecodeError as e:
            tracer.end_span(span.span_id, error=f"JSON 解析错误：{e}")
            return {"error": str(e), "raw_output": ""}
        except Exception as e:
            tracer.end_span(span.span_id, error=str(e))
            raise
