"""
全局配置管理。
从环境变量加载配置，提供合理的默认值。
支持 DeepSeek（OpenAI 兼容）和 Anthropic Claude 两种 Provider。
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# 从项目根目录加载 .env 文件
load_dotenv(Path(__file__).parent.parent / ".env")


class Config:
    """从环境变量加载的应用配置。"""

    # LLM 提供商："deepseek" 或 "anthropic"
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "deepseek")

    # Anthropic 配置
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6")

    # DeepSeek 配置（OpenAI 兼容接口）
    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

    # GitHub 配置
    GITHUB_TOKEN: str = os.getenv("GITHUB_TOKEN", "")
    GITHUB_REPO: str = os.getenv("GITHUB_REPO", "")

    # 审查参数
    MAX_FILES_PER_BATCH: int = 20          # 每批最多审查文件数
    MAX_DIFF_SIZE_BYTES: int = 500_000     # Diff 最大字节数（500KB）
    CONFIDENCE_THRESHOLD: float = 0.6      # 报告问题的最低置信度

    # 追踪输出目录
    TRACE_DIR: Path = Path(__file__).parent.parent / "data" / "traces"

    # 报告输出目录
    OUTPUT_DIR: Path = Path(__file__).parent.parent / "data" / "reports"

    @classmethod
    def validate(cls) -> list[str]:
        """检查必要配置项。返回缺失项列表。"""
        missing = []
        if cls.LLM_PROVIDER == "anthropic" and not cls.ANTHROPIC_API_KEY:
            missing.append("ANTHROPIC_API_KEY")
        elif cls.LLM_PROVIDER == "deepseek" and not cls.DEEPSEEK_API_KEY:
            missing.append("DEEPSEEK_API_KEY")
        elif cls.LLM_PROVIDER not in ("anthropic", "deepseek"):
            missing.append(f"LLM_PROVIDER 必须是 'anthropic' 或 'deepseek'，当前为 '{cls.LLM_PROVIDER}'")
        return missing

    @classmethod
    def get_api_key(cls) -> str:
        """获取当前 Provider 的 API Key。"""
        if cls.LLM_PROVIDER == "anthropic":
            return cls.ANTHROPIC_API_KEY
        return cls.DEEPSEEK_API_KEY

    @classmethod
    def get_model(cls) -> str:
        """获取当前 Provider 的模型名。"""
        if cls.LLM_PROVIDER == "anthropic":
            return cls.ANTHROPIC_MODEL
        return cls.DEEPSEEK_MODEL

    @classmethod
    def ensure_dirs(cls) -> None:
        """创建必要的输出目录。"""
        cls.TRACE_DIR.mkdir(parents=True, exist_ok=True)
        cls.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# 全局单例
config = Config()
