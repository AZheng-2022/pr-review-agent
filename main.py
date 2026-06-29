#!/usr/bin/env python3
"""
PR Review Agent — CLI 入口

用法：
    # 审查当前分支对 main 的变更
    python main.py --repo . --source main --target HEAD

    # 审查指定分支
    python main.py --repo /path/to/repo --source main --target feature/my-feature

    # 审查 GitHub PR
    python main.py --pr 42

    # 审查并自动创建 GitHub Issue
    python main.py --repo . --source main --target feature/x --create-issues
"""
import argparse
import sys
from pathlib import Path

# 确保 src 可导入
sys.path.insert(0, str(Path(__file__).parent))

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.markdown import Markdown

from src.config import config, Config
from src.orchestration.review_graph import PRReviewOrchestrator
from src.tools.github_tools import create_review_issue

console = Console()


def print_finding_table(report):
    """将发现以 Rich 表格形式打印。"""
    if not report.findings:
        console.print(Panel("✅ 未发现问题！", style="green"))
        return

    table = Table(title=f"审查发现 — {report.pr_title}")
    table.add_column("ID", style="dim", width=10)
    table.add_column("严重度", width=10)
    table.add_column("类别", width=12)
    table.add_column("文件", width=30)
    table.add_column("标题", width=50)

    severity_styles = {
        "critical": "bold red",
        "high": "red",
        "medium": "yellow",
        "low": "dim",
    }

    for f in report.findings:
        style = severity_styles.get(f.severity.value, "")
        table.add_row(
            f.id,
            f"[{style}]{f.severity.value}[/]",
            f.category.value,
            f.file_path,
            f.title,
        )

    console.print(table)


def print_detailed_findings(report):
    """打印每条发现的完整详情。"""
    for i, f in enumerate(report.findings):
        color = {"critical": "red", "high": "red", "medium": "yellow", "low": "white"}[f.severity.value]
        console.print(
            Panel(
                f"[bold {color}]{f.severity.value.upper()}[/] — {f.title}\n\n"
                f"**文件：**{f.file_path}"
                + (f"（第 {f.line_start}-{f.line_end} 行）" if f.line_start else "")
                + f"\n\n**描述：**\n{f.description}\n\n"
                f"**修复建议：**\n{f.suggestion}\n\n"
                f"**置信度：**{f.confidence:.0%}",
                title=f"{f.id} — {f.category.value}",
                border_style=color,
            )
        )


def main():
    parser = argparse.ArgumentParser(
        description="PR Review Agent — 多 Agent 代码审查系统",
    )
    parser.add_argument("--repo", default=".", help="Git 仓库路径")
    parser.add_argument("--source", default="main", help="基准分支（如 main）")
    parser.add_argument("--target", default="HEAD", help="目标分支（如 feature/x）")
    parser.add_argument("--pr", help="GitHub PR 编号（使用 GITHUB_REPO 环境变量）")
    parser.add_argument("--create-issues", action="store_true", help="自动为发现创建 GitHub Issue")
    parser.add_argument("--min-severity", default="low", choices=["critical", "high", "medium", "low"])
    parser.add_argument("--provider", default=None, choices=["deepseek", "anthropic"], help="LLM 提供商（覆盖 .env 配置）")
    parser.add_argument("--model", default=None, help="模型名（覆盖 .env 配置）")
    parser.add_argument("--output", default=None, help="报告 JSON 输出路径")

    args = parser.parse_args()

    # 校验配置
    missing = Config.validate()
    if missing:
        console.print(f"[red]缺少环境变量：{missing}[/]")
        console.print(f"请在 .env 文件中配置 {config.LLM_PROVIDER.upper()}_API_KEY")
        sys.exit(1)

    Config.ensure_dirs()

    console.print(Panel.fit(
        "[bold cyan]🚀 PR Review Agent[/]\n"
        f"仓库：{args.repo} | 基准：{args.source} → 目标：{args.target or f'PR #{args.pr}'}"
        f"\n提供商：{config.LLM_PROVIDER} | 模型：{config.get_model()}",
        border_style="cyan",
    ))

    # 运行审查
    orchestrator = PRReviewOrchestrator(provider=args.provider, model=args.model)
    report = orchestrator.review(
        repo_path=args.repo,
        source_ref=args.source,
        target_ref=args.target,
        pr_number=args.pr,
    )

    # 打印结果
    console.print(Markdown(report.summary))
    print_finding_table(report)
    print_detailed_findings(report)

    console.print(f"\n⏱️  审查耗时 {report.review_duration_seconds:.1f}s")
    console.print(f"🔍 {len(report.findings)} 个问题 | "
                  f"🔴 {report.critical_count} 严重 | "
                  f"🟠 {sum(1 for f in report.findings if f.severity.value == 'high')} 高优先级")

    # 保存报告
    if args.output:
        output_path = Path(args.output)
    else:
        output_path = Config.OUTPUT_DIR / f"review-{report.reviewed_at[:19].replace(':', '-')}.json"
    output_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    console.print(f"📄 报告已保存：{output_path}")

    # 创建 GitHub Issue
    if args.create_issues:
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        min_order = severity_order[args.min_severity]
        severity_tag = {"critical": "严重", "high": "高优先级", "medium": "中优先级", "low": "低优先级"}

        for f in report.deduped_findings:
            if severity_order.get(f.severity.value, 4) <= min_order:
                body = (
                    f"## {f.title}\n\n"
                    f"**严重度：**{f.severity.value} | **类别：**{f.category.value}\n\n"
                    f"### 问题描述\n{f.description}\n\n"
                    f"### 位置\n`{f.file_path}`"
                    + (f"（第 {f.line_start}-{f.line_end} 行）" if f.line_start else "")
                    + f"\n\n### 修复建议\n{f.suggestion}\n\n"
                    f"---\n*由 PR Review Agent 自动发现（置信度：{f.confidence:.0%}）*"
                )
                result = create_review_issue({
                    "title": f"[{severity_tag.get(f.severity.value, f.severity.value)}] {f.title}",
                    "body": body,
                    "severity": f.severity.value,
                })
                console.print(f"  {result}")


if __name__ == "__main__":
    main()
