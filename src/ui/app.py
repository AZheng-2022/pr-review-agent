"""
PR Review Agent — Streamlit 可视化控制台。
提供审查配置、实时进度、结果展示和历史查看。
运行方式：streamlit run src/ui/app.py
"""
import sys
import time
from pathlib import Path

# 确保项目根目录可导入
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import streamlit as st

from src.config import Config, config
from src.orchestration.review_graph import PRReviewOrchestrator
from src.models.findings import Severity, Category

st.set_page_config(
    page_title="PR Review Agent",
    page_icon="🔍",
    layout="wide",
)

# ---------------------------------------------------------------------------
# 侧边栏 — 配置
# ---------------------------------------------------------------------------

st.sidebar.title("🔍 PR Review Agent")
st.sidebar.markdown("多 Agent 代码审查 · 基于 LLM")

st.sidebar.markdown("---")
st.sidebar.header("⚙️ 配置")

# LLM 提供商选择
provider = st.sidebar.selectbox(
    "LLM 提供商",
    ["deepseek", "anthropic"],
    index=0 if config.LLM_PROVIDER == "deepseek" else 1,
    help="DeepSeek（推荐）或 Anthropic Claude",
)

api_key = st.sidebar.text_input(
    "API Key",
    value=config.DEEPSEEK_API_KEY if provider == "deepseek" else config.ANTHROPIC_API_KEY,
    type="password",
    help="对应的 API Key",
)

model = st.sidebar.selectbox(
    "模型",
    ["deepseek-chat", "claude-sonnet-4-6", "claude-opus-4-8", "claude-haiku-4-5"],
    index=0,
    help="使用的模型名称",
)

st.sidebar.markdown("---")
st.sidebar.header("📂 仓库")

repo_path = st.sidebar.text_input("仓库路径", value=".", help="本地 Git 仓库路径")
source_ref = st.sidebar.text_input("基准分支", value="main", help="如 main、master")
target_ref = st.sidebar.text_input("目标分支", value="HEAD", help="如 feature/x 或 HEAD")

pr_number = st.sidebar.text_input(
    "GitHub PR 编号（可选）",
    value="",
    help="填写后将从 GitHub 获取 PR 详情",
)

create_issues = st.sidebar.checkbox(
    "自动创建 GitHub Issue",
    value=False,
    help="为每条发现自动创建一个 Issue",
)

min_severity = st.sidebar.selectbox(
    "最低报告严重度",
    ["low", "medium", "high", "critical"],
    index=0,
    help="低于此严重度的发现将被忽略",
)

# ---------------------------------------------------------------------------
# 主区域
# ---------------------------------------------------------------------------

st.title("🔍 PR 代码审查 Agent")
st.markdown(
    "三个专业 AI Agent 并行审查你的代码——"
    "**🐛 Bug 猎人**、**🔒 安全审查员**、**✨ 代码质量审查员**——"
    "然后合并去重，生成审查报告。"
)

# 三列展示 Agent 能力
col1, col2, col3 = st.columns(3)
with col1:
    st.info("**🐛 Bug 猎人**\n\n逻辑错误、空指针、边界情况、竞态条件")
with col2:
    st.warning("**🔒 安全审查员**\n\n注入攻击、XSS、认证缺陷、密钥泄露")
with col3:
    st.success("**✨ 代码质量审查员**\n\n性能、命名、复杂度、最佳实践")

st.markdown("---")

# ---------------------------------------------------------------------------
# 执行审查
# ---------------------------------------------------------------------------

if st.button("🚀 开始审查", type="primary", use_container_width=True):
    if not api_key:
        st.error("请在侧边栏输入 API Key。")
        st.stop()

    # 用 UI 输入覆盖配置
    config.LLM_PROVIDER = provider
    if provider == "deepseek":
        config.DEEPSEEK_API_KEY = api_key
    else:
        config.ANTHROPIC_API_KEY = api_key

    Config.ensure_dirs()

    with st.spinner("🔍 正在进行多 Agent 审查..."):
        # 进度占位
        progress = st.progress(0, "正在获取代码上下文...")
        status_text = st.empty()

        try:
            orchestrator = PRReviewOrchestrator(provider=provider, model=model)
            report = orchestrator.review(
                repo_path=repo_path,
                source_ref=source_ref,
                target_ref=target_ref,
                pr_number=pr_number or None,
            )

            progress.progress(100, "审查完成！")
            status_text.success(f"✅ 审查完成，耗时 {report.review_duration_seconds:.1f}s")

        except Exception as e:
            st.error(f"审查失败：{e}")
            st.stop()

    # -----------------------------------------------------------------------
    # 结果展示
    # -----------------------------------------------------------------------

    st.markdown("---")
    st.header("📊 审查结果")

    # 指标卡片行
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("发现总数", len(report.findings))
    m2.metric("🔴 严重", report.critical_count)
    m3.metric("🟠 高优先级", sum(1 for f in report.findings if f.severity == Severity.HIGH))
    m4.metric("🟡 中优先级", sum(1 for f in report.findings if f.severity == Severity.MEDIUM))
    m5.metric("⚪ 低优先级", sum(1 for f in report.findings if f.severity == Severity.LOW))

    # 总结
    st.markdown("### 总结")
    st.markdown(report.summary)

    # 按类别分布
    st.markdown("### 按类别分布")
    cat_data = report.by_category
    cat_cols = st.columns(5)
    categories = [
        ("🐛 Bug", Category.BUG),
        ("🔒 安全", Category.SECURITY),
        ("✨ 风格", Category.STYLE),
        ("⚡ 性能", Category.PERFORMANCE),
        ("📚 最佳实践", Category.BEST_PRACTICE),
    ]
    for (label, cat), col in zip(categories, cat_cols):
        count = len(cat_data[cat])
        col.metric(label, count)

    # 发现详情
    st.markdown("---")
    st.header(f"🔎 全部发现（{len(report.deduped_findings)} 条，已去重）")

    for f in report.deduped_findings:
        severity_color = {
            "critical": "#ff4b4b",
            "high": "#ff8c00",
            "medium": "#ffd700",
            "low": "#a0a0a0",
        }[f.severity.value]

        severity_cn = {"critical": "严重", "high": "高", "medium": "中", "low": "低"}

        with st.expander(
            f"{f.id} [{severity_cn.get(f.severity.value, f.severity.value)}] {f.title} — {f.file_path}"
        ):
            cols = st.columns([3, 1])
            with cols[0]:
                st.markdown(f"**严重度：**:{severity_color}[{severity_cn.get(f.severity.value, f.severity.value)}]")
                st.markdown(f"**类别：**`{f.category.value}`")
                st.markdown(
                    f"**文件：**`{f.file_path}`"
                    + (f"（第 {f.line_start}-{f.line_end} 行）" if f.line_start else "")
                )
                st.markdown("**问题描述：**")
                st.markdown(f.description)
                st.markdown("**修复建议：**")
                st.markdown(f.suggestion)
            with cols[1]:
                st.metric("置信度", f"{f.confidence:.0%}")
                if f.references:
                    st.markdown("**参考资料：**")
                    for ref in f.references:
                        st.markdown(f"- [{ref}]({ref})")

            if f.code_snippet:
                st.code(f.code_snippet, language="python")

    # -----------------------------------------------------------------------
    # 创建 Issue（可选）
    # -----------------------------------------------------------------------

    if create_issues and report.findings:
        st.markdown("---")
        st.header("📝 GitHub Issue")
        if st.button("为所有发现创建 Issue", type="secondary"):
            from src.tools.github_tools import create_review_issue

            severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
            min_order = severity_order.get(min_severity, 4)
            severity_tag = {"critical": "严重", "high": "高优先级", "medium": "中优先级", "low": "低优先级"}
            severity_cn = {"critical": "严重", "high": "高", "medium": "中", "low": "低"}

            created = 0
            for f in report.deduped_findings:
                if severity_order.get(f.severity.value, 4) > min_order:
                    continue
                body = (
                    f"## {f.title}\n\n"
                    f"**严重度：**{severity_cn.get(f.severity.value, f.severity.value)} | "
                    f"**类别：**{f.category.value}\n\n"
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
                st.success(result)
                created += 1

            st.success(f"已创建 {created} 个 Issue！")

else:
    st.markdown("---")
    st.markdown("### 👈 在侧边栏配置仓库和分支，然后点击「开始审查」")
    st.markdown(
        """
        #### 工作流程：
        1. **获取上下文** — 拉取 git diff、变更文件列表和最近提交
        2. **并行审查** — 三个专业 AI Agent 同时审查代码变更
        3. **去重合并** — 重叠的发现被合并，保留最高严重度
        4. **生成报告** — 结构化的审查报告，包含可操作的修复建议
        5. **创建 Issue**（可选）— 自动为每条发现创建 GitHub Issue
        """
    )

# ---------------------------------------------------------------------------
# 侧边栏 — 审查历史
# ---------------------------------------------------------------------------

st.sidebar.markdown("---")
st.sidebar.header("📋 审查历史")

traces_dir = Config.TRACE_DIR
if traces_dir.exists():
    traces = sorted(traces_dir.glob("trace-*.json"), reverse=True)[:10]
    for t in traces:
        st.sidebar.text(t.name[:40])
else:
    st.sidebar.text("暂无审查记录")
