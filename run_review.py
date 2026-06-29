#!/usr/bin/env python3
"""
Tool-Calling Code Review — Agent uses git tools to explore the repo,
read complete files, and find issues. No code truncation.
"""
import sys
import re
import json
import concurrent.futures
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from src.tracing.tracer import tracer
from src.tools.github_tools import create_review_issue
from src.models.findings import Finding, ReviewReport, Severity, Category, VerdictStatus
from src.tools.git_tools import register_git_tools
from src.tools.github_tools import register_github_tools
from src.config import config, Config
from src.llm import LLMClient
from src.agents.verifier import VerifierAgent

# Register tools (git + github)
register_git_tools()
register_github_tools()
from src.tools.registry import tool_registry

TARGET_REPO = "E:/Code/VibeCoding/Skill-First-Hybrid-RAG"

# Key directories/files the agent should explore
REVIEW_SCOPE = [
    "backend/app.py",
    "backend/config.py",
    "backend/api/chat.py",
    "backend/api/files.py",
    "backend/api/sessions.py",
    "backend/graph/agent.py",
    "backend/graph/session_manager.py",
    "backend/knowledge_retrieval/orchestrator.py",
    "backend/knowledge_retrieval/hybrid_retriever.py",
    "backend/knowledge_retrieval/skill_retriever_agent.py",
    "backend/tools/terminal_tool.py",
    "backend/tools/python_repl_tool.py",
    "backend/tools/fetch_url_tool.py",
]

# ---------------------------------------------------------------------------
# Tool handler — routes tool calls for the target repo
# ---------------------------------------------------------------------------

def tool_handler(tool_name: str, args: dict) -> str:
    """Handle tool calls from agents, setting repo_path to target repo."""
    args = dict(args)  # copy
    if "repo_path" not in args:
        args["repo_path"] = TARGET_REPO
    return tool_registry.execute(tool_name, args)

# ---------------------------------------------------------------------------
# Agent System Prompts (Chinese, tool-calling aware)
# ---------------------------------------------------------------------------

def make_system_prompt(role_en: str, role_cn: str, focus: str) -> str:
    return f"""你是一名资深{role_cn}专家，负责审查一个 Python 项目的代码。

## 你的定位
你只关注{role_cn}方面的问题，不要审查其他方面。

## 审查范围
你需要审查以下文件：
{chr(10).join(f'- {f}' for f in REVIEW_SCOPE)}

## 工作方式（重要！）
1. 使用 `get_file_content` 工具读取完整文件内容（每次读一个文件）
2. 不要猜测代码内容，必须实际读取文件
3. 读完足够的文件后，进行分析，输出 JSON 格式的发现列表
4. 每个文件最多 2000 行，都可以完整读取

{focus}

## 输出格式（生死攸关！必须严格遵守！）
审查完成后，你必须只输出纯 JSON。不要加 ```json 标记！不要加 markdown！不要加任何解释文字！
第一个字符必须是 '{{'，最后一个字符必须是 '}}'。

格式：
{{
  "findings": [
    {{
      "id": "{role_en.upper()}-001",
      "title": "问题简短标题（中文）",
      "description": "详细描述：为什么是问题、触发条件、影响范围（中文）",
      "severity": "critical|high|medium|low",
      "category": "{role_en}|security|style|performance|best_practice",
      "file_path": "backend/xxx.py",
      "line_start": 行号,
      "line_end": 行号,
      "code_snippet": "有问题的代码片段",
      "suggestion": "具体修复建议，带代码示例（中文）",
      "confidence": 0.9,
      "references": []
    }}
  ],
  "summary": "整体评估总结（中文）"
}}

## 注意事项
- title、description、suggestion 必须用中文
- 只报告真实问题，confidence < 0.6 不报告
- 每个发现必须有具体文件和行号
- 没有发现问题时 findings 为空数组 []
"""

AGENT_CONFIGS = {
    "bug": {
        "role_cn": "Bug 发现",
        "focus": """## 审查重点
1. **逻辑错误**：条件判断错误、off-by-one、错误的运算符
2. **空指针/None 引用**：未检查就访问属性
3. **边界情况**：空列表/字符串、边界值、异常输入
4. **竞态条件**：异步代码中缺少 await、共享可变状态
5. **错误处理**：吞掉的异常、缺少 try-except、忽略错误返回值
6. **类型错误**：类型不匹配、不安全的类型转换
7. **资源泄漏**：未关闭的连接、文件句柄、事件监听器
8. **状态管理**：过期的闭包、错误的状态更新""",
    },
    "security": {
        "role_cn": "安全审查",
        "focus": """## 审查重点
1. **注入攻击**：SQL 注入、命令注入、模板注入（字符串拼接构建查询=红线）
2. **认证授权**：端点缺少认证、弱 Token、硬编码凭据
3. **敏感数据暴露**：API Key/Token/密码在代码或日志中
4. **SSRF**：用户控制的 URL 被服务器请求
5. **路径遍历**：用户输入用于文件路径未做过滤
6. **命令执行**：任意命令/代码执行风险
7. **CORS 配置**：过于宽松的跨域配置
8. **反序列化**：pickle/eval 等危险操作""",
    },
    "style": {
        "role_cn": "代码质量",
        "focus": """## 审查重点
1. **性能**：N+1 查询、不必要的内存分配、缺少缓存
2. **阻塞操作**：async 上下文中的同步 I/O
3. **命名**：不清晰的变量/函数名、不一致的命名风格
4. **函数复杂度**：过长函数、深层嵌套、职责过多
5. **魔法数字**：应该提取为常量的硬编码值
6. **死代码**：未使用的导入、不可达代码
7. **最佳实践**：SOLID 违反、缺少抽象、紧耦合
8. **可维护性**：重复代码、不一致的错误处理模式""",
    },
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

Config.ensure_dirs()

print("=" * 60)
print(f"  PR Review Agent — {config.LLM_PROVIDER.upper()} / {config.get_model()}")
print(f"  Mode: Tool-Calling（Agent 自主读文件，无截断）")
print(f"  Target: {TARGET_REPO}")
print(f"  Scope: {len(REVIEW_SCOPE)} files")
print(f"  Tools: {tool_registry.list_tools()}")
print("=" * 60)

# Run agents
print("\n[1/3] Running 3 specialist agents in parallel...")
print("       Each agent will call tools to read files as needed.\n")

tracer.new_trace()
root_span = tracer.start_span(name="full_review_tool_calling")


def extract_json(text: str) -> dict:
    """Multi-strategy JSON extraction. Saves debug on failure."""
    text = text.strip()

    # Strategy 1: 直接解析
    try:
        d = json.loads(text)
        if "findings" in d or "verdicts" in d:
            return d
    except json.JSONDecodeError:
        pass

    # Strategy 2: 找到最后一个 '{'，用括号计数提取完整 JSON 对象
    # 这是处理「分析文字 + 末尾 JSON」最可靠的方式
    last_brace = text.rfind('{')
    if last_brace >= 0:
        depth = 0
        in_string = False
        escape = False
        for i in range(last_brace, len(text)):
            ch = text[i]
            if escape:
                escape = False
                continue
            if ch == '\\' and in_string:
                escape = True
                continue
            if ch == '"':
                in_string = not in_string
                continue
            if in_string:
                continue
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    try:
                        d = json.loads(text[last_brace:i+1])
                        if "findings" in d or "verdicts" in d:
                            return d
                    except json.JSONDecodeError:
                        pass
                    break

    # Strategy 3: 从 ``` 代码块中提取（遍历所有）
    for candidate in re.findall(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL):
        try:
            d = json.loads(candidate.strip())
            if "findings" in d or "verdicts" in d:
                return d
        except json.JSONDecodeError:
            continue

    # Strategy 4: 搜索含 "findings" 或 "verdicts" 的 JSON 对象
    for key in ["findings", "verdicts"]:
        for match in re.finditer(r'\{\s*"' + key + r'"\s*:', text):
            start = match.start()
            depth = 0
            in_string = False
            escape = False
            for i in range(start, len(text)):
                ch = text[i]
                if escape:
                    escape = False
                    continue
                if ch == '\\' and in_string:
                    escape = True
                    continue
                if ch == '"':
                    in_string = not in_string
                    continue
                if in_string:
                    continue
                if ch == '{':
                    depth += 1
                elif ch == '}':
                    depth -= 1
                    if depth == 0:
                        try:
                            d = json.loads(text[start:i+1])
                            if key in d:
                                return d
                        except json.JSONDecodeError:
                            pass
                        break

    # 全部失败 — 保存 debug
    import time
    path = Path(f"data/debug_extract_{int(time.time())}.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"  ⚠ JSON 提取失败，原始输出已保存到 {path}")
    return {"findings": [], "summary": ""}


def run_agent(role_en: str) -> tuple[str, str]:
    """Run one specialist agent with tool-calling loop."""
    cfg = AGENT_CONFIGS[role_en]
    system_prompt = make_system_prompt(role_en, cfg["role_cn"], cfg["focus"])
    llm = LLMClient()

    name = f"{role_en.upper()}Agent"
    print(f"  [{name}] 启动...")

    user_msg = f"请审查项目代码中的{cfg['role_cn']}问题。先用 get_file_content 逐个读取文件，然后给出分析结果。"
    result = llm.chat_with_tools(
        system=system_prompt,
        user_message=user_msg,
        tools=tool_registry.get_anthropic_tools(),
        tool_handler=tool_handler,
        max_rounds=20,
        max_tokens=16384,  # 加大输出限制，避免 JSON 截断
    )
    print(f"  [{name}] 完成（{len(result)} 字符）")
    return name, result


all_findings = []
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
    futures = {
        executor.submit(run_agent, role): role
        for role in AGENT_CONFIGS
    }
    for future in concurrent.futures.as_completed(futures):
        try:
            name, result_text = future.result(timeout=180)
        except Exception as e:
            print(f"  [{futures[future]}] 异常: {e}")
            continue

        # Robust JSON extraction
        data = extract_json(result_text)
        findings_list = data.get("findings", [])
        print(f"  [{name}] 发现 {len(findings_list)} 个问题")
        for f in findings_list:
            f["id"] = f"{name}-{len(all_findings)+1:03d}"
        all_findings.extend(findings_list)

tracer.end_span(root_span.span_id)
tracer.save()

# ---------------------------------------------------------------------------
# Parse & Deduplicate
# ---------------------------------------------------------------------------

print(f"\n[2/3] 解析 {len(all_findings)} 个原始发现...")

findings = []
for raw in all_findings:
    try:
        finding = Finding(
            id=raw.get("id", f"FIND-{len(findings)+1:03d}"),
            title=raw.get("title", "未命名"),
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
        print(f"  跳过异常数据: {raw.get('title', '?')[:40]} — {e}")

# Dedup
seen = set()
deduped = []
for f in sorted(findings, key=lambda x: (x.severity_order(), -x.confidence)):
    key = (f.file_path, f.title[:50])
    if key not in seen:
        seen.add(key)
        deduped.append(f)

print(f"  解析: {len(findings)}, 去重后: {len(deduped)}")

# ---------------------------------------------------------------------------
# Phase 3: 验证阶段 —— Verifier Agent 逐条二次确认
# ---------------------------------------------------------------------------

print(f"\n[3/4] 验证 Agent 逐条二次确认...")

verdicts = []

if deduped:
    # 构建发现列表给 Verifier
    findings_json = json.dumps(
        [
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
            for f in deduped
        ],
        ensure_ascii=False,
        indent=2,
    )

    verifier = VerifierAgent()
    # 先按文件分组，减少重复读取
    files_needed = sorted(set(f.file_path for f in deduped))
    file_list = "\n".join(f"- {fp}" for fp in files_needed)

    verifier_prompt = f"""请逐条验证以下 {len(deduped)} 条代码审查发现。

## 高效验证策略
1. 先按文件分组，相同文件的发现一起验证
2. 对每个文件，先用 get_file_content 读取一次完整内容
3. 然后逐条判断该文件相关的所有发现是否真实
4. 不要重复读取同一个文件！

## 需要读取的文件列表
{file_list}

## 待验证的发现列表
{findings_json}

## 裁决标准
- confirmed：代码中确实存在该问题
- false_positive：代码中不存在该问题（如声称"函数被截断"但实际完整）
- uncertain：无法从代码层面确定，需要运行时验证

请逐条验证，读取文件后输出裁决 JSON。注意控制工具调用次数，不要超过 15 轮。"""

    print(f"  Verifier 启动，待验证 {len(deduped)} 条发现（涉及 {len(files_needed)} 个文件）...")
    # 直接用 llm.chat_with_tools 传自定义 tool_handler（注入 repo_path）
    verifier_output = verifier.llm.chat_with_tools(
        system=verifier.system_prompt,
        user_message=verifier_prompt,
        tools=tool_registry.get_anthropic_tools(),
        tool_handler=tool_handler,     # 关键：用自定义 handler 注入 TARGET_REPO
        max_rounds=30,
        max_tokens=16384,
    )
    verdict_data = extract_json(verifier_output)
    verdicts_raw = verdict_data.get("verdicts", [])

    print(f"  Verifier 完成，输出 {len(verdicts_raw)} 条裁决")

    for v in verdicts_raw:
        try:
            verdicts.append({
                "finding_id": v.get("finding_id", ""),
                "status": v.get("status", "uncertain"),
                "reasoning": v.get("reasoning", ""),
                "corrected_severity": v.get("corrected_severity"),
            })
        except Exception:
            continue

# 统计裁决结果
confirmed = [v for v in verdicts if v["status"] == "confirmed"]
fp_list = [v for v in verdicts if v["status"] == "false_positive"]
uncertain = [v for v in verdicts if v["status"] == "uncertain"]
print(f"  裁决结果：✅ 确认 {len(confirmed)} | ❌ 误报 {len(fp_list)} | ❓ 不确定 {len(uncertain)}")

# 将裁决信息附加到发现上
for f in deduped:
    matched = next((v for v in verdicts if v["finding_id"] == f.id), None)
    if matched:
        # 将裁决信息追加到 description 中
        verdict_emoji = {"confirmed": "✅", "false_positive": "❌", "uncertain": "❓"}
        emoji = verdict_emoji.get(matched["status"], "")
        f.description += (
            f"\n\n---\n**{emoji} 二次验证结果：{matched['status']}**\n"
            f"验证理由：{matched['reasoning']}"
        )
        if matched.get("corrected_severity"):
            f.description += f"\n严重度修正：{matched['corrected_severity']}"

# ---------------------------------------------------------------------------
# Phase 4: 创建 GitHub Issues（只提确认的 + 不确定的，跳过误报）
# ---------------------------------------------------------------------------

print(f"\n[4/4] 创建 GitHub Issues（跳过误报）...")

severity_tag = {"critical": "严重", "high": "高优先级", "medium": "中优先级", "low": "低优先级"}
severity_cn = {"critical": "严重", "high": "高", "medium": "中", "low": "低"}
category_cn = {
    "bug": "Bug", "security": "安全",
    "style": "代码风格", "performance": "性能", "best_practice": "最佳实践",
}
severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}

# 获取误报的 finding_id 集合
fp_ids = {v["finding_id"] for v in fp_list}

created = 0
skipped = 0
for f in deduped:
    # 跳过误报（用 ID 包含匹配，因为 Verifier 可能用了不同的 ID 格式）
    is_fp = any(f.id in fp_id or fp_id in f.id for fp_id in fp_ids)
    if is_fp:
        print(f"  ⏭️  [误报] {f.title[:50]}... → 跳过")
        skipped += 1
        continue

    if severity_order.get(f.severity.value, 4) > 2:
        continue  # skip low

    verdict = next((v for v in verdicts if v["finding_id"] == f.id), None)
    verdict_note = ""
    if verdict:
        v_emoji = {"confirmed": "✅ 已验证", "uncertain": "❓ 待人工确认"}
        verdict_note = f"\n\n### 二次验证\n**{v_emoji.get(verdict['status'], '')}**：{verdict['reasoning']}"

    body = (
        f"## {f.title}\n\n"
        f"**严重程度:** {severity_cn.get(f.severity.value, f.severity.value)} | "
        f"**类别:** {category_cn.get(f.category.value, f.category.value)}\n\n"
        f"### 问题描述\n{f.description}\n\n"
        f"### 位置\n`{f.file_path}`"
        + (f"（第 {f.line_start}-{f.line_end} 行）" if f.line_start else "")
        + f"\n\n### 修复建议\n{f.suggestion}\n"
    )
    if f.code_snippet:
        body += f"\n### 相关代码\n```python\n{f.code_snippet}\n```\n"
    body += verdict_note
    body += f"\n---\n*由 PR Review Agent 自动发现 [{f.id}]（置信度: {f.confidence:.0%}）*"

    result = create_review_issue({
        "title": f"[{severity_tag.get(f.severity.value, f.severity.value)}] {f.title}",
        "body": body,
        "severity": f.severity.value,
    })
    print(f"  [{f.severity.value}] {f.title[:50]}... → {result}")
    created += 1

print(f"\n{'='*60}")
print(f"  ✅ 完成！创建了 {created} 个 Issue，跳过了 {skipped} 个误报")
print(f"  裁决分布：✅ {len(confirmed)} 确认 | ❌ {len(fp_list)} 误报 | ❓ {len(uncertain)} 不确定")
print(f"  📊 Trace: data/traces/")
print(f"{'='*60}")
