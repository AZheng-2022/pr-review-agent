"""
可扩展的工具注册中心。
工具按 JSON Schema 定义注册，与 MCP（Model Context Protocol）概念对齐。
"""
from typing import Any
from collections.abc import Callable

# 工具处理器签名：接收 (工具名, 参数字典)，返回字符串结果
ToolHandler = Callable[[str, dict[str, Any]], str]


class ToolRegistry:
    """
    Agent 可调用的工具注册表。
    每个工具包含：名称、描述、输入 Schema（JSON Schema）、处理器函数。
    """

    def __init__(self):
        self._tools: dict[str, dict[str, Any]] = {}       # 工具定义
        self._handlers: dict[str, ToolHandler] = {}       # 处理器函数

    def register(
        self,
        name: str,
        description: str,
        input_schema: dict[str, Any],
        handler: ToolHandler,
    ) -> None:
        """注册新工具。同名重复注册会抛出 ValueError。"""
        if name in self._tools:
            raise ValueError(f"工具 '{name}' 已注册。")
        self._tools[name] = {
            "name": name,
            "description": description,
            "input_schema": {
                "type": "object",
                "properties": input_schema.get("properties", {}),
                "required": input_schema.get("required", []),
            },
        }
        self._handlers[name] = handler

    def get_anthropic_tools(self) -> list[dict[str, Any]]:
        """返回 Anthropic API 格式的所有工具定义。"""
        return list(self._tools.values())

    def execute(self, name: str, args: dict[str, Any]) -> str:
        """按名称执行工具，返回结果字符串。"""
        if name not in self._handlers:
            return f"错误：未知工具 '{name}'。可用工具：{list(self._handlers.keys())}"
        try:
            return self._handlers[name](name, args)
        except Exception as e:
            return f"工具 '{name}' 执行异常：{e}"

    def list_tools(self) -> list[str]:
        """列出已注册的工具名。"""
        return list(self._tools.keys())

    @property
    def tools(self) -> dict[str, dict[str, Any]]:
        return self._tools


# 全局单例
tool_registry = ToolRegistry()
