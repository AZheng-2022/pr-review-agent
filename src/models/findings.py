"""
PR 审查发现的数据模型。
所有 Agent 均产出此格式的结构化输出。
"""
from enum import Enum
from datetime import datetime
from pydantic import BaseModel, Field


class VerdictStatus(str, Enum):
    """验证 Agent 对发现做出的裁决。"""
    CONFIRMED = "confirmed"          # 确认为真实问题
    FALSE_POSITIVE = "false_positive"  # 确认为误报
    UNCERTAIN = "uncertain"          # 无法确定，需人工判断


class Verdict(BaseModel):
    """验证 Agent 对一条发现的裁决结果。"""
    finding_id: str = Field(description="被裁决的发现 ID")
    status: VerdictStatus = Field(description="裁决结果：确认 / 误报 / 不确定")
    reasoning: str = Field(description="裁决理由：为什么确认或否认这个发现")
    corrected_severity: str | None = Field(
        default=None,
        description="如果严重度判定有误，在此给出修正后的严重度"
    )


class Severity(str, Enum):
    """问题严重程度。"""
    CRITICAL = "critical"   # 必须修复 — 安全漏洞、数据丢失
    HIGH = "high"            # 应该修复 — 明确的 Bug
    MEDIUM = "medium"        # 建议修复 — 代码异味、轻微性能问题
    LOW = "low"              # 可选 — 风格细节


class Category(str, Enum):
    """问题类别。"""
    BUG = "bug"                  # 逻辑错误、边界情况、空指针
    SECURITY = "security"        # 注入、认证、敏感信息泄露
    STYLE = "style"              # 命名、结构、可读性
    PERFORMANCE = "performance"  # 复杂度、内存分配、数据库查询
    BEST_PRACTICE = "best_practice"  # 设计模式、惯用法、编码规范


class Finding(BaseModel):
    """审查 Agent 产出的单条发现。"""

    id: str = Field(description="发现唯一 ID，如 'BUG-001'")
    title: str = Field(description="问题一句话概括")
    description: str = Field(description="详细说明：错在哪、为什么是问题、影响范围")
    severity: Severity = Field(description="严重 / 高 / 中 / 低")
    category: Category = Field(description="Bug / 安全 / 风格 / 性能 / 最佳实践")
    file_path: str = Field(description="受影响文件的路径")
    line_start: int | None = Field(default=None, description="问题起始行号")
    line_end: int | None = Field(default=None, description="问题结束行号")
    code_snippet: str | None = Field(default=None, description="相关代码片段")
    suggestion: str = Field(description="可操作的修复建议")
    confidence: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Agent 对结论的置信度（0-1）"
    )
    references: list[str] = Field(
        default_factory=list,
        description="支持此发现的文档、CVE 或风格指南链接"
    )


class ReviewReport(BaseModel):
    """编排器产出的完整审查报告。"""

    pr_title: str = ""
    pr_url: str = ""
    branch: str = ""
    files_changed: int = 0
    total_lines_added: int = 0
    total_lines_removed: int = 0
    findings: list[Finding] = Field(default_factory=list)
    verdicts: list[Verdict] = Field(default_factory=list)  # 验证 Agent 的裁决
    summary: str = ""
    reviewed_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    review_duration_seconds: float = 0.0

    @property
    def confirmed_findings(self) -> list[Finding]:
        """经验证 Agent 确认的真实问题。"""
        confirmed_ids = {v.finding_id for v in self.verdicts if v.status == VerdictStatus.CONFIRMED}
        return [f for f in self.findings if f.id in confirmed_ids]

    @property
    def false_positives(self) -> list[Finding]:
        """经验证 Agent 确认为误报的问题。"""
        fp_ids = {v.finding_id for v in self.verdicts if v.status == VerdictStatus.FALSE_POSITIVE}
        return [f for f in self.findings if f.id in fp_ids]

    @property
    def confirmed_count(self) -> int:
        return len(self.confirmed_findings)

    @property
    def fp_count(self) -> int:
        return len(self.false_positives)

    @property
    def critical_count(self) -> int:
        """严重问题数量。"""
        return sum(1 for f in self.findings if f.severity == Severity.CRITICAL)

    @property
    def by_category(self) -> dict[Category, list[Finding]]:
        """按类别分组。"""
        result: dict[Category, list[Finding]] = {c: [] for c in Category}
        for f in self.findings:
            result[f.category].append(f)
        return result

    @property
    def deduped_findings(self) -> list[Finding]:
        """去除近重复的发现（同文件同位置）。"""
        seen: set[tuple[str, int | None, int | None]] = set()
        unique: list[Finding] = []
        for f in sorted(self.findings, key=lambda x: x.severity_order()):
            key = (f.file_path, f.line_start, f.line_end)
            if key not in seen:
                seen.add(key)
                unique.append(f)
        return unique


# 为 Finding 添加严重度排序辅助方法
def _severity_order(self) -> int:
    """返回严重度的数值排序权重（越小越严重）。"""
    order = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3}
    return order.get(self.severity, 4)


Finding.severity_order = _severity_order  # type: ignore[attr-defined]
