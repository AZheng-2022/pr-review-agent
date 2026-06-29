"""
GitHub API 工具集。
用于获取 PR 详情、创建 Issue、添加标签等操作。
"""
from typing import Any

import httpx

from src.config import config
from src.tools.registry import tool_registry


def _github_api(
    method: str,
    endpoint: str,
    json_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """发送带认证的 GitHub API 请求。"""
    headers = {
        "Authorization": f"Bearer {config.GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    url = f"https://api.github.com{endpoint}"
    try:
        with httpx.Client(timeout=30) as client:
            if method == "GET":
                resp = client.get(url, headers=headers)
            elif method == "POST":
                resp = client.post(url, headers=headers, json=json_data)
            elif method == "PATCH":
                resp = client.patch(url, headers=headers, json=json_data)
            else:
                return {"error": f"不支持的 HTTP 方法：{method}"}

            if resp.status_code >= 400:
                return {"error": f"GitHub API {resp.status_code}：{resp.text[:500]}"}
            return resp.json() if resp.text else {}
    except Exception as e:
        return {"error": str(e)}


# ---------------------------------------------------------------------------
# 工具处理器
# ---------------------------------------------------------------------------

def fetch_pr(args: dict[str, Any]) -> str:
    """
    从 GitHub 获取 PR 详情。
    返回：标题、描述、源/目标分支、变更文件列表。
    """
    repo = args.get("repo", config.GITHUB_REPO)
    pr_number = args.get("pr_number", "")

    if not repo or not pr_number:
        return "错误：'repo' 和 'pr_number' 参数为必填。"

    data = _github_api("GET", f"/repos/{repo}/pulls/{pr_number}")
    if "error" in data:
        return str(data["error"])

    # 同时获取变更文件列表
    files_data = _github_api("GET", f"/repos/{repo}/pulls/{pr_number}/files")

    result_parts = [
        f"PR #{pr_number}：{data.get('title', '未知')}",
        f"状态：{data.get('state', '未知')}",
        f"基准分支：{data.get('base', {}).get('ref', '未知')} → 源分支：{data.get('head', {}).get('ref', '未知')}",
        f"作者：{data.get('user', {}).get('login', '未知')}",
        f"描述：{data.get('body', '(无)')[:2000]}",
        f"Diff 链接：{data.get('diff_url', '未知')}",
    ]

    if isinstance(files_data, list):
        result_parts.append(f"\n变更文件（{len(files_data)} 个）：")
        for f in files_data:
            result_parts.append(
                f"  {f.get('status', '?')}：{f.get('filename', '?')} "
                f"（+{f.get('additions', 0)} -{f.get('deletions', 0)}）"
            )

    return "\n".join(result_parts)


def create_review_issue(args: dict[str, Any]) -> str:
    """根据审查发现创建 GitHub Issue。"""
    repo = args.get("repo", config.GITHUB_REPO)
    title = args.get("title", "审查发现")
    body = args.get("body", "")
    labels = args.get("labels", ["code-review"])
    severity = args.get("severity", "medium")

    if not repo:
        return "错误：'repo' 参数为必填（请设置 GITHUB_REPO 环境变量）。"

    # 严重度 → 标签映射
    severity_labels = {
        "critical": ["code-review", "critical", "bug"],
        "high": ["code-review", "high-priority", "bug"],
        "medium": ["code-review", "medium-priority"],
        "low": ["code-review", "low-priority", "enhancement"],
    }
    final_labels = list(set(labels + severity_labels.get(severity, ["code-review"])))

    data = _github_api(
        "POST",
        f"/repos/{repo}/issues",
        json_data={
            "title": title,
            "body": body,
            "labels": final_labels,
        },
    )

    if "error" in data:
        return f"创建 Issue 失败：{data['error']}"

    return f"Issue 已创建：{data.get('html_url', '未知链接')}"


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------

def register_github_tools() -> None:
    """将 GitHub 工具注册到全局工具注册中心。"""
    tool_registry.register(
        name="fetch_pr",
        description="从 GitHub 获取 PR 详情：标题、描述、分支信息和变更文件列表。",
        input_schema={
            "properties": {
                "repo": {"type": "string", "description": "仓库名（owner/repo 格式）"},
                "pr_number": {"type": "string", "description": "PR 编号"},
            },
            "required": ["pr_number"],
        },
        handler=lambda _, args: fetch_pr(args),
    )

    tool_registry.register(
        name="create_review_issue",
        description="根据审查发现创建 GitHub Issue。每个确认的发现调用一次。",
        input_schema={
            "properties": {
                "repo": {"type": "string", "description": "仓库名（owner/repo 格式）"},
                "title": {"type": "string", "description": "Issue 标题（概括发现）"},
                "body": {"type": "string", "description": "详细描述，包含位置和修复建议"},
                "severity": {"type": "string", "enum": ["critical", "high", "medium", "low"]},
                "labels": {"type": "array", "items": {"type": "string"}, "description": "附加标签"},
            },
            "required": ["title", "body"],
        },
        handler=lambda _, args: create_review_issue(args),
    )
