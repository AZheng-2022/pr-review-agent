"""
多 Provider 统一 LLM 客户端。
支持 Anthropic Claude（原生 SDK）和 DeepSeek（OpenAI 兼容接口）。

核心能力：工具调用循环、结构化 JSON 提取。
"""
import json
import re
from typing import Any
from collections.abc import Callable

from openai import OpenAI

from src.config import config


class LLMClient:
    """
    统一 LLM 客户端，根据配置路由到对应的 Provider。
    对外接口与 Provider 无关 —— Agent 调用 chat() / chat_with_tools()
    时无需关心底层用的是哪个模型。
    """

    def __init__(
        self,
        provider: str | None = None,
        model: str | None = None,
    ):
        self.provider = provider or config.LLM_PROVIDER
        self.model = model or config.get_model()
        self._anthropic_client = None   # Anthropic SDK 客户端（懒加载）
        self._openai_client = None      # OpenAI 兼容客户端（懒加载）

    @property
    def anthropic(self):
        """懒加载 Anthropic 客户端。"""
        if self._anthropic_client is None:
            import anthropic
            self._anthropic_client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
        return self._anthropic_client

    @property
    def openai_client(self):
        """懒加载 OpenAI 兼容客户端（DeepSeek 等）。"""
        if self._openai_client is None:
            self._openai_client = OpenAI(
                api_key=config.DEEPSEEK_API_KEY,
                base_url=config.DEEPSEEK_BASE_URL,
            )
        return self._openai_client

    # ------------------------------------------------------------------
    # 公开接口
    # ------------------------------------------------------------------

    def chat(
        self,
        system: str,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> Any:
        """单轮对话，返回 Provider 原生响应对象。"""
        if self.provider == "anthropic":
            return self._chat_anthropic(system, messages, tools, temperature, max_tokens)
        else:
            return self._chat_openai(system, messages, tools, temperature, max_tokens)

    def chat_with_tools(
        self,
        system: str,
        user_message: str,
        tools: list[dict[str, Any]],
        tool_handler: Callable[[str, dict[str, Any]], str],
        max_rounds: int = 10,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> str:
        """
        带自动工具调用循环的多轮对话。
        流程：调用 → 工具使用 → 结果 → 调用 → … → 最终文本。
        返回最终的文本响应。
        """
        if self.provider == "anthropic":
            return self._tool_loop_anthropic(
                system, user_message, tools, tool_handler,
                max_rounds, temperature, max_tokens,
            )
        else:
            return self._tool_loop_openai(
                system, user_message, tools, tool_handler,
                max_rounds, temperature, max_tokens,
            )

    def extract_json(
        self,
        system: str,
        user_message: str,
        temperature: float = 0.1,
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        """请求结构化 JSON 输出，返回解析后的字典。"""
        if self.provider == "anthropic":
            return self._extract_json_anthropic(system, user_message, temperature, max_tokens)
        else:
            return self._extract_json_openai(system, user_message, temperature, max_tokens)

    # ------------------------------------------------------------------
    # Anthropic 实现
    # ------------------------------------------------------------------

    def _chat_anthropic(
        self, system: str, messages: list[dict[str, str]],
        tools: list[dict[str, Any]] | None, temperature: float, max_tokens: int,
    ):
        """Anthropic 原生消息 API 调用。"""
        params: dict[str, Any] = {
            "model": self.model,
            "system": system,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            # Anthropic 使用 "input_schema" 字段，与工具注册格式一致
            params["tools"] = tools
        return self.anthropic.messages.create(**params)

    def _tool_loop_anthropic(
        self, system: str, user_message: str, tools: list[dict[str, Any]],
        tool_handler: Callable, max_rounds: int, temperature: float, max_tokens: int,
    ) -> str:
        """Anthropic 工具调用循环：调用 → 工具使用 → 回传结果 → 继续。"""
        messages: list[dict[str, Any]] = [{"role": "user", "content": user_message}]

        for _ in range(max_rounds):
            response = self._chat_anthropic(system, messages, tools, temperature, max_tokens)

            tool_uses: list[tuple[str, str, dict[str, Any]]] = []
            text_parts: list[str] = []

            for block in response.content:
                if block.type == "text":
                    text_parts.append(block.text)
                elif block.type == "tool_use":
                    tool_uses.append((block.id, block.name, block.input))

            # 没有工具调用 → 返回文本
            if not tool_uses:
                return "\n".join(text_parts)

            # 构建 assistant 消息加入历史
            assistant_content: list[dict[str, Any]] = []
            for block in response.content:
                if block.type == "text":
                    assistant_content.append({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    assistant_content.append({
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input,
                    })
            messages.append({"role": "assistant", "content": assistant_content})

            # 执行工具并收集结果
            tool_results: list[dict[str, Any]] = []
            for tool_id, tool_name, tool_input in tool_uses:
                result = tool_handler(tool_name, tool_input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tool_id,
                    "content": result,
                })
            messages.append({"role": "user", "content": tool_results})

        return "已达最大工具调用轮数。"

    def _extract_json_anthropic(
        self, system: str, user_message: str, temperature: float, max_tokens: int,
    ) -> dict[str, Any]:
        """Anthropic 的 JSON 提取：直接调用后解析文本。"""
        response = self._chat_anthropic(
            system, [{"role": "user", "content": user_message}], None, temperature, max_tokens,
        )
        text = response.content[0].text if response.content else "{}"
        return _parse_json(text)

    # ------------------------------------------------------------------
    # OpenAI 兼容实现（DeepSeek）
    # ------------------------------------------------------------------

    def _to_openai_tools(self, tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """将 Anthropic 格式的工具定义转换为 OpenAI function-calling 格式。"""
        openai_tools = []
        for t in tools:
            schema = t.get("input_schema", {})
            openai_tools.append({
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": {
                        "type": "object",
                        "properties": schema.get("properties", {}),
                        "required": schema.get("required", []),
                    },
                },
            })
        return openai_tools

    def _chat_openai(
        self, system: str, messages: list[dict[str, str]],
        tools: list[dict[str, Any]] | None, temperature: float, max_tokens: int,
    ):
        """OpenAI 兼容的聊天补全 API 调用。"""
        msgs = [{"role": "system", "content": system}] + messages
        params: dict[str, Any] = {
            "model": self.model,
            "messages": msgs,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            params["tools"] = self._to_openai_tools(tools)
        return self.openai_client.chat.completions.create(**params)

    def _tool_loop_openai(
        self, system: str, user_message: str, tools: list[dict[str, Any]],
        tool_handler: Callable, max_rounds: int, temperature: float, max_tokens: int,
    ) -> str:
        """OpenAI 兼容的工具调用循环。"""
        msgs: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_message},
        ]
        openai_tools = self._to_openai_tools(tools)

        for _ in range(max_rounds):
            response = self.openai_client.chat.completions.create(
                model=self.model,
                messages=msgs,
                tools=openai_tools,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            msg = response.choices[0].message

            # 无工具调用 → 返回文本
            if not msg.tool_calls:
                return msg.content or ""

            # 追加 assistant 消息（含工具调用）
            assistant_msg: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in msg.tool_calls
            ]
            msgs.append(assistant_msg)

            # 执行工具并回传结果
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}
                result = tool_handler(tc.function.name, args)
                msgs.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })

        return "已达最大工具调用轮数。"

    def _extract_json_openai(
        self, system: str, user_message: str, temperature: float, max_tokens: int,
    ) -> dict[str, Any]:
        """OpenAI 兼容的 JSON 提取。"""
        response = self._chat_openai(
            system, [{"role": "user", "content": user_message}], None, temperature, max_tokens,
        )
        text = response.choices[0].message.content or "{}"
        return _parse_json(text)


# ------------------------------------------------------------------
# JSON 解析工具函数
# ------------------------------------------------------------------

def _parse_json(text: str) -> dict[str, Any]:
    """从 LLM 输出中健壮地提取 JSON。尝试多种策略。"""
    text = text.strip()

    # 策略 1：直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 策略 2：从 ```json ... ``` 代码块中提取（遍历所有）
    remaining = text
    while "```json" in remaining:
        _, _, after = remaining.partition("```json")
        if "```" in after:
            candidate, _, rest = after.partition("```")
            try:
                d = json.loads(candidate.strip())
                if "findings" in d or d:
                    return d
            except json.JSONDecodeError:
                pass
            remaining = rest
        else:
            break

    # 策略 3：从通用 ``` 代码块中提取
    remaining = text
    while "```" in remaining:
        _, _, after = remaining.partition("```")
        if "```" in after:
            candidate, _, rest = after.partition("```")
            try:
                d = json.loads(candidate.strip())
                if d:
                    return d
            except json.JSONDecodeError:
                pass
            remaining = rest
        else:
            break

    # 策略 4：用正则找到含 "findings" 键的最外层 JSON 对象
    m = re.search(r'\{[^{}]*"findings"\s*:\s*\[.*?\][^{}]*\}', text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group())
        except json.JSONDecodeError:
            pass

    return {}
