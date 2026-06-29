"""
Git 操作工具集。
Agent 通过这些工具读取 diff、文件内容、提交历史等。
"""
import subprocess
from pathlib import Path
from typing import Any

from src.tools.registry import tool_registry


def _run_git(args: list[str], cwd: str | None = None) -> str:
    """执行 git 命令，返回 stdout 或错误信息。"""
    try:
        result = subprocess.run(
            ["git"] + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",    # 强制 UTF-8，避免 Windows GBK 编码问题
            errors="replace",     # 无法解码的字符用替代符
            timeout=30,
        )
        if result.returncode != 0:
            return f"Git 错误：{result.stderr.strip()}"
        return result.stdout.strip()
    except FileNotFoundError:
        return "错误：git 未安装或不在 PATH 中。"
    except subprocess.TimeoutExpired:
        return "错误：git 命令超时（30 秒）。"


# ---------------------------------------------------------------------------
# 工具处理器
# ---------------------------------------------------------------------------

def get_diff(args: dict[str, Any]) -> str:
    """
    获取两个 ref 之间的完整 unified diff。
    用于查看 PR 或分支间的所有变更。

    参数：
        repo_path: 仓库路径（默认 "."）
        source_ref: 基准分支（如 'main'）
        target_ref: 目标分支（如 'feature/x'）
    """
    repo_path = args.get("repo_path", ".")
    source_ref = args.get("source_ref", "main")
    target_ref = args.get("target_ref", "HEAD")

    # 先找共同祖先，再做 diff
    merge_base = _run_git(["merge-base", source_ref, target_ref], cwd=repo_path)
    if merge_base.startswith("Git 错误") or merge_base.startswith("错误"):
        return merge_base

    diff = _run_git(["diff", f"{merge_base}..{target_ref}"], cwd=repo_path)
    return diff if diff else "（未发现变更）"


def get_changed_files(args: dict[str, Any]) -> str:
    """列出两个 ref 之间的变更文件及状态（A=新增, M=修改, D=删除）。"""
    repo_path = args.get("repo_path", ".")
    source_ref = args.get("source_ref", "main")
    target_ref = args.get("target_ref", "HEAD")

    merge_base = _run_git(["merge-base", source_ref, target_ref], cwd=repo_path)
    if merge_base.startswith("Git 错误") or merge_base.startswith("错误"):
        return merge_base

    files = _run_git(
        ["diff", "--name-status", f"{merge_base}..{target_ref}"],
        cwd=repo_path,
    )
    return files if files else "（未变更任何文件）"


def get_file_content(args: dict[str, Any]) -> str:
    """
    读取指定 ref 下的文件完整内容。
    用于 Agent 按需查看代码上下文。

    参数：
        repo_path: 仓库路径
        file_path: 文件相对路径（必填）
        ref: Git 引用（默认 HEAD）
    """
    repo_path = args.get("repo_path", ".")
    file_path = args.get("file_path", "")
    ref = args.get("ref", "HEAD")

    if not file_path:
        return "错误：file_path 参数为必填。"

    content = _run_git(["show", f"{ref}:{file_path}"], cwd=repo_path)
    if content.startswith("Git 错误") or content.startswith("fatal"):
        # 尝试从工作目录直接读取
        full_path = Path(repo_path) / file_path
        if full_path.exists():
            return full_path.read_text(encoding="utf-8", errors="replace")
    return content


def get_diff_for_file(args: dict[str, Any]) -> str:
    """获取单个文件在两个 ref 之间的 diff。"""
    repo_path = args.get("repo_path", ".")
    file_path = args.get("file_path", "")
    source_ref = args.get("source_ref", "main")
    target_ref = args.get("target_ref", "HEAD")

    if not file_path:
        return "错误：file_path 参数为必填。"

    merge_base = _run_git(["merge-base", source_ref, target_ref], cwd=repo_path)
    if merge_base.startswith("Git 错误") or merge_base.startswith("错误"):
        return merge_base

    diff = _run_git(
        ["diff", f"{merge_base}..{target_ref}", "--", file_path],
        cwd=repo_path,
    )
    return diff if diff else f"（{file_path} 无变更）"


def get_recent_commits(args: dict[str, Any]) -> str:
    """获取最近的提交记录，帮助 Agent 理解 PR 上下文。"""
    repo_path = args.get("repo_path", ".")
    count = args.get("count", 10)
    branch = args.get("branch", "HEAD")

    log = _run_git(
        ["log", branch, f"-{count}", "--oneline", "--no-decorate"],
        cwd=repo_path,
    )
    return log if log else "（无提交记录）"


# ---------------------------------------------------------------------------
# 注册所有 Git 工具
# ---------------------------------------------------------------------------

def register_git_tools() -> None:
    """将 Git 工具注册到全局工具注册中心。"""
    tool_registry.register(
        name="get_diff",
        description="获取两个 git ref 之间的完整 unified diff。先调用此工具查看全局变更。",
        input_schema={
            "properties": {
                "repo_path": {"type": "string", "description": "Git 仓库路径"},
                "source_ref": {"type": "string", "description": "基准分支，如 'main'"},
                "target_ref": {"type": "string", "description": "PR 分支，如 'feature/x'"},
            },
            "required": ["source_ref", "target_ref"],
        },
        handler=lambda _, args: get_diff(args),
    )

    tool_registry.register(
        name="get_changed_files",
        description="列出所有变更文件及状态（A=新增, M=修改, D=删除）。在深入具体文件前先调用。",
        input_schema={
            "properties": {
                "repo_path": {"type": "string", "description": "Git 仓库路径"},
                "source_ref": {"type": "string", "description": "基准分支"},
                "target_ref": {"type": "string", "description": "PR 分支"},
            },
            "required": ["source_ref", "target_ref"],
        },
        handler=lambda _, args: get_changed_files(args),
    )

    tool_registry.register(
        name="get_file_content",
        description="读取指定 git ref 下的文件完整内容。用于查看完整代码上下文。",
        input_schema={
            "properties": {
                "repo_path": {"type": "string", "description": "Git 仓库路径"},
                "file_path": {"type": "string", "description": "相对于仓库根目录的文件路径"},
                "ref": {"type": "string", "description": "Git 引用，默认 HEAD"},
            },
            "required": ["file_path"],
        },
        handler=lambda _, args: get_file_content(args),
    )

    tool_registry.register(
        name="get_diff_for_file",
        description="获取单个文件的 diff。当需要聚焦审查特定文件时使用。",
        input_schema={
            "properties": {
                "repo_path": {"type": "string", "description": "Git 仓库路径"},
                "file_path": {"type": "string", "description": "文件路径"},
                "source_ref": {"type": "string", "description": "基准分支"},
                "target_ref": {"type": "string", "description": "PR 分支"},
            },
            "required": ["file_path", "source_ref", "target_ref"],
        },
        handler=lambda _, args: get_diff_for_file(args),
    )

    tool_registry.register(
        name="get_recent_commits",
        description="获取最近的提交记录，帮助理解 PR 的背景和意图。",
        input_schema={
            "properties": {
                "repo_path": {"type": "string", "description": "Git 仓库路径"},
                "count": {"type": "integer", "description": "获取的提交数量"},
                "branch": {"type": "string", "description": "分支名，默认 HEAD"},
            },
        },
        handler=lambda _, args: get_recent_commits(args),
    )
