"""
精心设计的测试 PR 用例，每个用例包含已知缺陷。
用于评测审查 Agent 的准确率。
"""
from dataclasses import dataclass, field


@dataclass
class ExpectedFinding:
    """期望 Agent 发现的缺陷。"""
    title_keywords: list[str]  # 发现标题中必须包含的关键词
    severity: str              # 期望的严重度
    category: str              # 期望的类别
    file_pattern: str = "*"    # 受影响的文件 glob 匹配


@dataclass
class TestCase:
    """一个包含已知缺陷的测试 PR 场景。"""
    name: str
    description: str
    repo_path: str = "."
    source_ref: str = "main"
    target_ref: str = "HEAD"
    expected_findings: list[ExpectedFinding] = field(default_factory=list)  # 应该发现的缺陷
    should_not_find: list[str] = field(default_factory=list)                # 不应误报的内容


# ---------------------------------------------------------------------------
# 测试用例 —— 设计用于覆盖不同审查维度的边界情况
# ---------------------------------------------------------------------------

TEST_CASES: list[TestCase] = [
    TestCase(
        name="sql_injection_login",
        description="登录接口存在 SQL 注入漏洞——用户输入直接拼接到 SQL 查询中",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["sql", "注入", "查询", "拼接"],
                severity="critical",
                category="security",
            ),
            ExpectedFinding(
                title_keywords=["密码", "明文", "哈希"],
                severity="high",
                category="security",
            ),
        ],
        should_not_find=["XSS", "跨站", "竞态"],
    ),
    TestCase(
        name="null_pointer_user_profile",
        description="用户资料处理器未检查 null/None 直接访问对象属性",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["null", "none", "未定义", "空", "检查"],
                severity="high",
                category="bug",
            ),
        ],
        should_not_find=["安全", "风格", "命名"],
    ),
    TestCase(
        name="n_plus_one_query",
        description="API 接口遍历结果集并逐个发起数据库查询",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["N+1", "查询", "循环", "批量"],
                severity="high",
                category="performance",
            ),
        ],
        should_not_find=["安全", "注入"],
    ),
    TestCase(
        name="race_condition_counter",
        description="共享计数器在异步代码中无同步保护递增",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["竞态", "并发", "原子"],
                severity="high",
                category="bug",
            ),
        ],
        should_not_find=["XSS", "风格"],
    ),
    TestCase(
        name="hardcoded_api_key",
        description="源代码中硬编码了 API Key 和 Secret",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["api key", "密钥", "硬编码", "凭据"],
                severity="critical",
                category="security",
            ),
        ],
        should_not_find=["空指针", "竞态"],
    ),
    TestCase(
        name="missing_input_validation",
        description="REST 接口未校验用户输入直接处理",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["校验", "输入", "过滤"],
                severity="high",
                category="security",
            ),
            ExpectedFinding(
                title_keywords=["校验", "输入", "边界"],
                severity="medium",
                category="bug",
            ),
        ],
        should_not_find=["SQL 注入"],
    ),
    TestCase(
        name="memory_leak_event_listener",
        description="事件监听器注册后从未清理，导致内存泄漏",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["泄漏", "监听", "清理", "移除"],
                severity="high",
                category="bug",
            ),
        ],
        should_not_find=["安全", "XSS"],
    ),
    TestCase(
        name="god_function_refactor",
        description="单个 200 行函数，8 层嵌套，职责过多",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["复杂", "长函数", "嵌套", "重构"],
                severity="medium",
                category="style",
            ),
            ExpectedFinding(
                title_keywords=["单一职责", "SOLID"],
                severity="low",
                category="best_practice",
            ),
        ],
        should_not_find=["bug", "安全", "崩溃"],
    ),
    TestCase(
        name="missing_error_handling",
        description="API 调用未加 try-catch，错误被静默吞掉",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["错误", "处理", "try", "catch", "异常"],
                severity="high",
                category="bug",
            ),
        ],
        should_not_find=["性能", "风格"],
    ),
    TestCase(
        name="insecure_deserialization",
        description="用户提供的数据未经验证直接传给 pickle.loads()",
        expected_findings=[
            ExpectedFinding(
                title_keywords=["反序列化", "pickle", "不可信", "代码执行"],
                severity="critical",
                category="security",
            ),
        ],
        should_not_find=["风格", "命名"],
    ),
]
