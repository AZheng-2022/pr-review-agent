# 🔍 PR Review Agent — 多智能体代码审查系统

四个专业 AI Agent 并行审查代码，由验证 Agent 逐条二次确认后，自动创建 GitHub Issue。支持 **DeepSeek** 和 **Claude** 双模型。

---

## 架构

```
目标代码仓库
       │
       ▼
┌──────────────────────┐
│   审查编排器          │
│   列出文件 → 并行分发  │
│   → 去重 → 创建 Issue  │
└──┬────────┬──────────┘
   │        │        │
┌──▼──┐ ┌──▼──┐ ┌───▼──┐
│ 🐛  │ │ 🔒  │ │  ✨  │   3 个专业 Agent
│ Bug │ │安全 │ │代码  │   通过 Git 工具读完整文件
│猎人 │ │审查 │ │质量  │
└──┬──┘ └──┬──┘ └───┬──┘
   │       │        │
   └───────┼────────┘
           ▼
┌──────────────────────┐
│  去重合并             │
└──────────┬───────────┘
           ▼
┌──────────────────────┐
│  🔍 验证 Agent       │  ← 独立验证，逐条确认
│  读实际代码，裁决真伪  │
│  ✅ 确认 ❌ 误报 ❓ 不确定│
└──────────┬───────────┘
           ▼
┌──────────────────────┐
│  创建 GitHub Issue    │
│  跳过误报，附带验证结果 │
└──────────────────────┘
```

## 核心特性

- **🐛 Bug 猎人** — 逻辑错误、空指针、边界情况、竞态条件、异常处理缺陷
- **🔒 安全审查** — 命令注入、SSRF、认证缺失、敏感信息泄露、CORS 配置
- **✨ 代码质量** — 性能问题、重复代码、函数复杂度、同步阻塞、最佳实践
- **🔍 验证 Agent** — 独立审查其他 Agent 的发现，读实际代码确认/否认/存疑
- **🔧 工具调用模式** — Agent 通过 Git 工具自主读取完整文件，零截断
- **🔗 GitHub 集成** — 自动创建带严重度标签和验证结果的中文 Issue
- **📊 评测框架** — 10 个标准测试用例，Precision / Recall / F1 指标
- **📈 全链路追踪** — 每次 Agent 操作记录为结构化 JSON，便于调试
- **🖥️ Web 界面** — Streamlit 可视化面板

## 快速开始

### 1. 安装

```bash
git clone https://github.com/AZheng-2022/pr-review-agent.git
cd pr-review-agent

# 用 Poetry 安装（推荐）
poetry install

# 如果要使用 Claude，附加安装
poetry install -E claude
```

### 2. 配置

```bash
cp .env.example .env
```

编辑 `.env`：

```ini
# 选择模型提供商（deepseek 或 anthropic）
LLM_PROVIDER=deepseek

# DeepSeek 配置
DEEPSEEK_API_KEY=sk-你的key
DEEPSEEK_MODEL=deepseek-chat

# GitHub 配置（创建 Issue 需要）
GITHUB_TOKEN=ghp_你的token
GITHUB_REPO=你的用户名/仓库名
```

### 3. 运行审查

```bash
# 工具调用模式（推荐）—— Agent 自主读文件，无截断
poetry run python run_review.py

# CLI 模式 —— 指定仓库和分支
poetry run python main.py --repo /path/to/repo --source main --target feature/xxx

# 审查 + 自动创建 GitHub Issue
poetry run python main.py --repo . --source main --target feature/xxx --create-issues
```

### 4. 启动 Web 界面

```bash
poetry run streamlit run src/ui/app.py
```

### 5. 运行评测

```bash
poetry run python -m src.eval.benchmark
```

## 项目结构

```
├── run_review.py                    # 工具调用模式入口（推荐）
├── main.py                          # CLI 入口
├── pyproject.toml                   # Poetry 项目配置
├── src/
│   ├── config.py                    # 多 Provider 配置（DeepSeek / Claude）
│   ├── llm.py                       # 统一 LLM 客户端 + 手写工具调用循环（~100 行）
│   ├── agents/
│   │   ├── base.py                  # Agent 基类（工具调用循环 + 结构化输出）
│   │   ├── bug_hunter.py            # Bug 猎人（逻辑错误、边界情况等）
│   │   ├── security_reviewer.py     # 安全审查（OWASP 对齐）
│   │   ├── style_reviewer.py        # 代码质量（性能、可维护性等）
│   │   └── verifier.py              # 验证 Agent（二次确认发现的真伪）
│   ├── tools/
│   │   ├── registry.py              # MCP 风格可扩展工具注册中心
│   │   ├── git_tools.py             # Git 操作（diff、读文件）
│   │   └── github_tools.py          # GitHub API（查 PR、创建 Issue）
│   ├── models/
│   │   └── findings.py              # Pydantic 数据模型（Finding、Verdict、ReviewReport）
│   ├── orchestration/
│   │   └── review_graph.py          # 编排器（审查→去重→验证→报告）
│   ├── eval/
│   │   ├── test_cases.py            # 10 个已知缺陷的测试用例
│   │   └── benchmark.py             # Precision / Recall / F1 评测
│   ├── tracing/
│   │   └── tracer.py                # 结构化 JSON 追踪系统
│   └── ui/
│       └── app.py                   # Streamlit 控制台
├── 使用手册.md                       # 完整使用指南
└── README.md
```

## 技术栈

| 层级 | 技术 | 说明 |
|------|------|------|
| 包管理 | **Poetry** | 依赖锁定，可复现构建 |
| LLM | DeepSeek / Claude | 双 Provider，一行配置切换 |
| 编排 | **手写状态机**（无框架依赖） | 清晰的多步骤 Pipeline，~100 行 |
| 数据校验 | Pydantic v2 | 类型安全的结构化输出 |
| Git | subprocess（UTF-8） | 直接读取仓库文件 |
| GitHub | REST API (httpx) | PR 查询 + Issue 创建 |
| UI | Streamlit | 快速原型，适合演示 |
| 追踪 | 自定义 JSON Tracer | 全链路可观测，无外部依赖 |

## 核心设计决策

1. **编排器-工人-验证者模式** — 一个编排器分解审查任务，三个工人并行执行，一个验证者独立裁决
2. **工具优先架构** — Agent 通过工具按需读取代码，而非把所有代码塞进 Prompt
3. **手写 Agent 循环** — 不依赖 LangChain/LangGraph，核心逻辑 `llm.py` 约 100 行，清晰可读
4. **结构化 JSON 输出** — 所有 Agent 返回 Pydantic 类型化的数据，自动去重
5. **置信度 + 二次验证** — 每个发现带置信度，验证 Agent 独立确认后过滤误报
6. **MCP 风格工具注册** — 工具通过 JSON Schema 注册，新增工具无需改动 Agent 代码
7. **多 Provider 支持** — LLM 层抽象了 Anthropic 原生格式和 OpenAI 兼容格式的差异

## 评测基准

评测框架包含 10 个测试场景：

| # | 测试场景 | 预期发现 |
|---|---------|---------|
| 1 | 登录接口 SQL 注入 | 严重安全 — SQL 注入 |
| 2 | 用户资料空指针 | 高 Bug — 空值检查 |
| 3 | N+1 查询 | 高性能 — 批量查询 |
| 4 | 计数器竞态条件 | 高 Bug — 竞态条件 |
| 5 | 硬编码 API Key | 严重安全 — 凭据暴露 |
| 6 | 缺少输入校验 | 高安全 + 中 Bug |
| 7 | 事件监听器内存泄漏 | 高 Bug — 资源泄漏 |
| 8 | 上帝函数重构 | 中代码风格 + 低最佳实践 |
| 9 | 缺少异常处理 | 高 Bug — 异常被吞 |
| 10 | 不安全反序列化 | 严重安全 — pickle 漏洞 |

指标：**精确率、召回率、F1 分数**（按测试用例 + 汇总）。

## 路线图

- [ ] LangGraph 状态机增强（条件路由、循环审查）
- [ ] GitLab / Gitee 支持
- [ ] PR 行内评论集成
- [ ] ChromaDB 历史发现数据库（趋势分析）
- [ ] 仓库级自定义审查规则（YAML 配置）
- [ ] 多语言专用审查器（Rust 借用检查、Python 类型注解等）
