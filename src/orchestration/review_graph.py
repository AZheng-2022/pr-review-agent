"""
PR 审查编排器 —— 协调 Bug 猎人、安全审查员和代码质量审查员三个 Agent，
然后由验证 Agent 二次确认发现，去重后生成最终报告。
"""
import json
import time
import concurrent.futures
from dataclasses import dataclass, field
from typing import Any

from src.agents.bug_hunter import BugHunterAgent
from src.agents.security_reviewer import SecurityReviewerAgent
from src.agents.style_reviewer import StyleReviewerAgent
from src.agents.verifier import VerifierAgent
from src.agents.base import BaseAgent
from src.models.findings import Finding, ReviewReport, Severity, Category, Verdict, VerdictStatus
from src.tools.git_tools import register_git_tools
from src.tools.github_tools import register_github_tools
from src.tools.registry import tool_registry
from src.tracing.tracer import TraceSpan, tracer


# 导入即注册所有工具
register_git_tools()
register_github_tools()

# Agent 输出 JSON 格式模板
FINDINGS_SCHEMA = """
{
  "findings": [
    {
      "id": "BUG-001",
      "title": "问题标题",
      "description": "详细描述",
      "severity": "critical|high|medium|low",
      "category": "bug|security|style|performance|best_practice",
      "file_path": "文件路径",
      "line_start": 42,
      "line_end": 45,
      "code_snippet": "代码片段",
      "suggestion": "修复建议",
      "confidence": 0.95
    }
  ],
  "summary": "评估总结"
}
"""


@dataclass
class ReviewState:
    """审查流水线中传递的状态对象。"""
    repo_path: str = "."
    source_ref: str = "main"
    target_ref: str = "HEAD"
    pr_number: str | None = None

    # 收集到的数据
    changed_files: str = ""
    diff: str = ""
    commits: str = ""

    # Agent 审查结果
    bug_findings: list[dict[str, Any]] = field(default_factory=list)
    security_findings: list[dict[str, Any]] = field(default_factory=list)
    style_findings: list[dict[str, Any]] = field(default_factory=list)

    # 最终输出
    all_findings: list[Finding] = field(default_factory=list)
    verdicts: list[Verdict] = field(default_factory=list)  # 验证 Agent 的裁决
    report: ReviewReport | None = None
    error: str | None = None


class PRReviewOrchestrator:
    """
    编排完整的 PR 审查流水线：
    1. 获取上下文（diff、文件列表、提交记录）
    2. 扇出到 3 个专业 Agent（并行执行）
    3. 收集并解析发现
    4. 去重并合并相似发现
    5. 生成最终 ReviewReport
    6. （可选）自动创建 GitHub Issue
    """

    def __init__(self, provider: str | None = None, model: str | None = None):
        self.provider = provider
        self.model = model
        self.bug_hunter = BugHunterAgent(provider=provider, model=model)
        self.security_reviewer = SecurityReviewerAgent(provider=provider, model=model)
        self.style_reviewer = StyleReviewerAgent(provider=provider, model=model)
        self.verifier = VerifierAgent(provider=provider, model=model)

    # ------------------------------------------------------------------
    # 第 1 步：获取上下文
    # ------------------------------------------------------------------

    def fetch_context(self, state: ReviewState) -> ReviewState:
        """收集审查所需的全部信息。"""
        span = tracer.start_span(name="fetch_context")

        state.changed_files = tool_registry.execute("get_changed_files", {
            "repo_path": state.repo_path,
            "source_ref": state.source_ref,
            "target_ref": state.target_ref,
        })

        state.diff = tool_registry.execute("get_diff", {
            "repo_path": state.repo_path,
            "source_ref": state.source_ref,
            "target_ref": state.target_ref,
        })

        state.commits = tool_registry.execute("get_recent_commits", {
            "repo_path": state.repo_path,
            "branch": state.target_ref,
            "count": 10,
        })

        tracer.end_span(span.span_id, metadata={
            "diff_size": len(state.diff),
            "files": state.changed_files[:200],
        })
        return state

    # ------------------------------------------------------------------
    # 第 2 步：并行审查
    # ------------------------------------------------------------------

    def _build_review_prompt(self, state: ReviewState, role: str) -> str:
        """为审查 Agent 构建详细的审查提示。"""
        return f"""
## PR 审查任务：{role}

### 变更文件
{state.changed_files}

### 最近提交
{state.commits}

### 完整 Diff
```diff
{state.diff[:30000]}
```

### 指令
通过你的专业视角分析以上 diff。每个发现必须包含：
- 精确的文件路径和行号（来自 diff 的 @@ 头部信息）
- 清晰的问题描述
- 具体、可操作的修复建议
- 置信度评分（0.0-1.0）

只关注你专业范围内的问题，忽略范围外的内容。
"""

    def run_parallel_review(self, state: ReviewState) -> ReviewState:
        """并行运行三个专业 Agent。"""
        span = tracer.start_span(name="parallel_review")

        agents_and_roles = [
            (self.bug_hunter, "Bug 和逻辑错误", "bug_findings"),
            (self.security_reviewer, "安全漏洞", "security_findings"),
            (self.style_reviewer, "代码质量和风格", "style_findings"),
        ]

        def review_worker(agent: BaseAgent, role: str) -> tuple[str, dict[str, Any]]:
            prompt = self._build_review_prompt(state, role)
            result = agent.run(prompt, trace_parent=span)
            return (role, self._parse_findings_json(result))

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            futures = {
                executor.submit(review_worker, agent, role): attr_name
                for agent, role, attr_name in agents_and_roles
            }
            for future in concurrent.futures.as_completed(futures):
                attr_name = futures[future]
                try:
                    role, findings_data = future.result(timeout=120)
                    setattr(state, attr_name, findings_data.get("findings", []))
                except Exception as e:
                    tracer.end_span(span.span_id, error=f"Agent {attr_name}：{e}")
                    setattr(state, attr_name, [])

        tracer.end_span(span.span_id)
        return state

    def _parse_findings_json(self, text: str) -> dict[str, Any]:
        """从 Agent 输出中提取 JSON 发现。对 markdown 代码块有容错能力。"""
        text = text.strip()
        # 尝试直接解析
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # 尝试从 markdown 代码块中提取
        markers = ["```json", "```"]
        for marker in markers:
            if marker in text:
                try:
                    inner = text.split(marker)[1]
                    if "```" in inner:
                        inner = inner.split("```")[0]
                    return json.loads(inner.strip())
                except (json.JSONDecodeError, IndexError):
                    continue
        return {"findings": [], "summary": f"(解析错误) {text[:200]}"}

    # ------------------------------------------------------------------
    # 第 3 步：收集并规范化发现
    # ------------------------------------------------------------------

    def collect_findings(self, state: ReviewState) -> ReviewState:
        """将所有 Agent 发现合并为 Finding 对象列表。"""
        span = tracer.start_span(name="collect_findings")

        all_raw = (
            state.bug_findings +
            state.security_findings +
            state.style_findings
        )

        findings: list[Finding] = []
        for raw in all_raw:
            try:
                finding = Finding(
                    id=raw.get("id", f"FIND-{len(findings)+1:03d}"),
                    title=raw.get("title", "未命名发现"),
                    description=raw.get("description", ""),
                    severity=Severity(raw.get("severity", "medium")),
                    category=Category(raw.get("category", "bug")),
                    file_path=raw.get("file_path", ""),
                    line_start=raw.get("line_start"),
                    line_end=raw.get("line_end"),
                    code_snippet=raw.get("code_snippet"),
                    suggestion=raw.get("suggestion", ""),
                    confidence=float(raw.get("confidence", 0.7)),
                    references=raw.get("references", []),
                )
                findings.append(finding)
            except Exception as e:
                # 跳过格式异常的发现
                continue

        state.all_findings = findings
        tracer.end_span(span.span_id, metadata={
            "raw_count": len(all_raw),
            "parsed_count": len(findings),
        })
        return state

    # ------------------------------------------------------------------
    # 第 4 步：去重
    # ------------------------------------------------------------------

    def deduplicate(self, state: ReviewState) -> ReviewState:
        """
        去除重复发现。满足以下任一条件视为重复：
        1. 指向同一文件且行号范围重叠
        2. 标题高度相似（词重叠率 > 70%）
        3. 从不同角度描述同一问题
        """
        span = tracer.start_span(name="deduplicate")

        findings = state.all_findings
        if not findings:
            tracer.end_span(span.span_id, metadata={"removed": 0})
            return state

        # 按严重度排序（严重的优先）→ 按置信度排序（高置信度优先）
        findings.sort(key=lambda f: (f.severity_order(), -f.confidence))

        kept: list[Finding] = []
        seen_locations: set[tuple[str, int | None, int | None]] = set()

        for f in findings:
            # 基于位置的去重
            loc_key = (f.file_path, f.line_start, f.line_end)
            if loc_key in seen_locations and loc_key != ("", None, None):
                continue
            seen_locations.add(loc_key)

            # 标题相似度检查（简单词重叠）
            title_words = set(f.title.lower().split())
            is_dup = False
            for existing in kept:
                existing_words = set(existing.title.lower().split())
                overlap = len(title_words & existing_words) / max(
                    len(title_words | existing_words), 1
                )
                if overlap > 0.7:
                    # 合并到已有发现：保留严重度更高的
                    is_dup = True
                    break
            if is_dup:
                continue

            kept.append(f)

        removed = len(findings) - len(kept)
        state.all_findings = kept
        tracer.end_span(span.span_id, metadata={"removed": removed, "kept": len(kept)})
        return state

    # ------------------------------------------------------------------
    # 第 5 步：验证 Agent 二次确认
    # ------------------------------------------------------------------

    def verify_findings(self, state: ReviewState) -> ReviewState:
        """
        由 Verifier Agent 逐条审查其他 Agent 的发现，
        读取实际代码进行二次确认，过滤误报。
        """
        span = tracer.start_span(name="verify_findings")

        findings = state.all_findings
        if not findings:
            tracer.end_span(span.span_id, metadata={"verdicts": 0})
            return state

        # 构建待验证发现列表
        findings_for_verifier = [
            {
                "id": f.id,
                "title": f.title,
                "description": f.description[:500],
                "severity": f.severity.value,
                "category": f.category.value,
                "file_path": f.file_path,
                "line_start": f.line_start,
                "line_end": f.line_end,
                "suggestion": f.suggestion[:300],
            }
            for f in findings
        ]

        prompt = f"""请逐条验证以下 {len(findings)} 条代码审查发现。

对每条发现，先用 get_file_content 读取对应文件的完整内容（repo_path 为 "{state.repo_path}"），然后判断该发现是否真实存在。

### 待验证发现
{json.dumps(findings_for_verifier, ensure_ascii=False, indent=2)}

### 重要
- 如果发现说"函数截断/不完整"，一定读完整文件确认
- 问题确实存在 → confirmed，不存在 → false_positive，无法确定 → uncertain
- 严重度不对的要修正"""

        verdict_data = self.verifier.run_structured(
            user_message=prompt,
            output_format='{"verdicts": [{"finding_id": "...", "status": "confirmed|false_positive|uncertain", "reasoning": "...", "corrected_severity": null}]}',
            trace_parent=span,
        )

        verdicts: list[Verdict] = []
        for v in verdict_data.get("verdicts", []):
            try:
                verdicts.append(Verdict(
                    finding_id=v.get("finding_id", ""),
                    status=VerdictStatus(v.get("status", "uncertain")),
                    reasoning=v.get("reasoning", ""),
                    corrected_severity=v.get("corrected_severity"),
                ))
            except Exception:
                continue

        # 对确认为误报的发现，降低其严重度并标记
        fp_ids = {v.finding_id for v in verdicts if v.status == VerdictStatus.FALSE_POSITIVE}
        for f in state.all_findings:
            if f.id in fp_ids:
                # 将误报的发现严重度降为 low 并添加标记
                f.title = f"[误报] {f.title}"
                f.description += f"\n\n⚠️ 验证 Agent 判定为误报"

        state.verdicts = verdicts
        tracer.end_span(span.span_id, metadata={
            "total": len(verdicts),
            "confirmed": sum(1 for v in verdicts if v.status == VerdictStatus.CONFIRMED),
            "false_positive": sum(1 for v in verdicts if v.status == VerdictStatus.FALSE_POSITIVE),
            "uncertain": sum(1 for v in verdicts if v.status == VerdictStatus.UNCERTAIN),
        })
        return state

    # ------------------------------------------------------------------
    # 第 6 步：生成报告
    # ------------------------------------------------------------------

    def generate_report(self, state: ReviewState) -> ReviewState:
        """创建最终审查报告。"""
        span = tracer.start_span(name="generate_report")

        # 从 changed_files 输出中统计文件数
        files_list = [l for l in state.changed_files.split("\n") if l.strip()]
        files_count = len(files_list)

        # 估算行数变更
        added = state.diff.count("\n+") - state.diff.count("\n+++")
        removed = state.diff.count("\n-") - state.diff.count("\n---")

        report = ReviewReport(
            pr_title=f"审查：{state.source_ref}..{state.target_ref}",
            pr_url="",
            branch=state.target_ref,
            files_changed=files_count,
            total_lines_added=max(added, 0),
            total_lines_removed=max(removed, 0),
            findings=state.all_findings,
            verdicts=state.verdicts,
            summary=self._generate_summary(state),
            review_duration_seconds=0.0,
        )
        state.report = report
        tracer.end_span(span.span_id, metadata={
            "critical": report.critical_count,
            "total_findings": len(report.findings),
        })
        return state

    def _generate_summary(self, state: ReviewState) -> str:
        """生成人类可读的总结。"""
        findings = state.all_findings
        if not findings:
            return "✅ 未发现问题。变更看起来不错！"

        by_severity = {s: 0 for s in Severity}
        by_cat = {c: 0 for c in Category}
        for f in findings:
            by_severity[f.severity] += 1
            by_cat[f.category] += 1

        lines = ["## 🔍 PR 审查总结\n"]
        lines.append(f"**共发现 {len(findings)} 个问题**\n")

        lines.append("### 按严重度")
        for sev, count in by_severity.items():
            if count:
                emoji = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "⚪"}
                lines.append(f"- {emoji.get(sev, '')} {sev.value}：{count}")

        lines.append("\n### 按类别")
        for cat, count in by_cat.items():
            if count:
                lines.append(f"- {cat.value}：{count}")

        if by_severity[Severity.CRITICAL] > 0:
            lines.append(f"\n⚠️ **{by_severity[Severity.CRITICAL]} 个严重问题** —— 合并前必须修复。")
        if by_severity[Severity.HIGH] > 0:
            lines.append(f"\n⚠️ **{by_severity[Severity.HIGH]} 个高优先级问题** —— 强烈建议修复。")

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 完整流水线
    # ------------------------------------------------------------------

    def review(
        self,
        repo_path: str = ".",
        source_ref: str = "main",
        target_ref: str = "HEAD",
        pr_number: str | None = None,
    ) -> ReviewReport:
        """
        运行完整的审查流水线。
        返回包含所有发现的 ReviewReport。
        """
        trace_id = tracer.new_trace()
        t_start = time.time()

        # 如果提供了 PR 编号，先通过 GitHub API 获取 PR 信息
        if pr_number:
            pr_info = tool_registry.execute("fetch_pr", {"pr_number": pr_number})

        state = ReviewState(
            repo_path=repo_path,
            source_ref=source_ref,
            target_ref=target_ref,
            pr_number=pr_number,
        )

        # 流水线执行
        state = self.fetch_context(state)
        state = self.run_parallel_review(state)
        state = self.collect_findings(state)
        state = self.deduplicate(state)
        state = self.verify_findings(state)    # 新增：验证 Agent 二次确认
        state = self.generate_report(state)

        # 记录耗时
        if state.report:
            state.report.review_duration_seconds = time.time() - t_start

        # 保存追踪数据
        trace_path = tracer.save()
        print(f"\n📊 追踪已保存：{trace_path}")
        print(tracer.summary())

        return state.report or ReviewReport(summary="审查失败", error=state.error)
