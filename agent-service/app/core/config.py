from pathlib import Path

from pydantic import Field, PostgresDsn, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 以当前文件为基准，找向上2级的父目录，也就是项目的根目录
APP_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_INSECURE_JWT_SECRET = "dev-insecure-secret-key-please-change-in-prod-32bytes"


class EnvSettings(BaseSettings):
    """公共settings，配置.env文件位置"""
    model_config = SettingsConfigDict(
        env_file=(APP_ROOT / ".env",),
        env_file_encoding="utf-8",
        extra="ignore",  # settings中未定义的字段被忽略
    )

class RAGSettings(EnvSettings):
    """RAG相关配置"""
    mineru_token: str | None = Field(alias="MINERU_TOKEN", default=None)
    milvus_host: str = Field(alias="MILVUS_HOST", default="127.0.0.1")
    milvus_port: int = Field(alias="MILVUS_PORT", default=19530)
    collection_name: str = Field(
        alias="MILVUS_COLLECTION_NAME",
        default="insurance_collection",
    )
    dashscope_api_key: str | None = Field(
        alias="DASHSCOPE_API_KEY",
        default=None,
    )
    embedding_model: str = Field(
        alias="EMBEDDING_MODEL",
        default="qwen3.7-text-embedding-flash",
    )

    @computed_field
    @property
    def milvus_url(self) -> str:
        return f"http://{self.milvus_host}:{self.milvus_port}"

class AppSettings(EnvSettings):
    """应用相关设置"""
    name: str = Field(alias="APP_NAME")
    host: str = Field(alias="APP_HOST", default="127.0.0.1")
    port: int = Field(alias="APP_PORT", default=8001)
    debug: bool = Field(alias="APP_DEBUG", default=True, description="是否开启FastAPI的DEBUG模式")
    cors_origins: str = Field(
        alias="CORS_ORIGINS",
        default="http://localhost:5173,http://127.0.0.1:5173",
        description="允许跨域的前端域名，多个用英文逗号分隔",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

class DatabaseSettings(EnvSettings):
    """数据库相关设置"""
    host: str = Field(alias="DB_HOST", default="localhost")
    port: int = Field(alias="DB_PORT", default=5432)
    name: str = Field(alias="DB_NAME", default="insurance")
    user: str = Field(alias="DB_USER", default="insurance")
    password: str = Field(alias="DB_PASSWORD", default="insurance123")
    echo: bool = Field(alias="DB_ECHO", default=False)
    pool_size: int = Field(alias="DB_POOL_SIZE", default=5)
    max_overflow: int = Field(alias="DB_MAX_OVERFLOW", default=10)
    pool_recycle: int = Field(alias="DB_POOL_RECYCLE", default=1800)

    def build_url(self, schema: str) -> str:
        """手动拼接数据库连接URL"""
        return PostgresDsn.build(
            scheme=schema,
            host=self.host,
            port=self.port,
            username=self.user,
            password=self.password,
            path=self.name,
        ).encoded_string()
    
    @computed_field
    @property
    def url(self) -> str:
        # 自动拼接URL路径
        return self.build_url("postgresql+asyncpg")

    @computed_field
    @property
    def checkpointer_url(self) -> str:
        # 自动拼接URL路径
        return self.build_url("postgresql")

class LLMSettings(EnvSettings):
    """模型相关配置"""
    api_key: str = Field(alias="DEEPSEEK_API_KEY")
    chat_model: str = Field(alias="CHAT_MODEL", default="deepseek-chat")
    agent_context_max_tokens: int = Field(
        alias="AGENT_CONTEXT_MAX_TOKENS",
        default=12000,
        description="业务子 Agent（推荐/理赔）上下文裁剪预算（approximate 单位）",
    )
    chitchat_context_max_tokens: int = Field(
        alias="CHITCHAT_CONTEXT_MAX_TOKENS",
        default=4000,
        description="闲聊子 Agent 上下文裁剪预算（approximate 单位）",
    )

class LoggingSettings(EnvSettings):
    """日志相关配置"""
    level: str = Field(alias="LOGGING_LEVEL", default="INFO") # 可选值：DEBUG、INFO、WARNING、ERROR、CRITICAL


class AuthSettings(EnvSettings):
    """认证与 JWT 相关配置"""

    jwt_secret_key: str = Field(
        alias="JWT_SECRET_KEY",
        default=DEFAULT_INSECURE_JWT_SECRET,
    )
    jwt_algorithm: str = Field(alias="JWT_ALGORITHM", default="HS256")
    access_token_expire_minutes: int = Field(
        alias="ACCESS_TOKEN_EXPIRE_MINUTES",
        default=30,
    )
    refresh_token_expire_days: int = Field(
        alias="REFRESH_TOKEN_EXPIRE_DAYS",
        default=7,
    )
    refresh_cookie_name: str = Field(
        alias="REFRESH_COOKIE_NAME",
        default="refresh_token",
    )
    refresh_cookie_secure: bool = Field(
        alias="REFRESH_COOKIE_SECURE",
        default=False,  # 本地 HTTP 开发环境为 False，线上 HTTPS 改为 True
    )

class RedisSettings(EnvSettings):
    """Redis 相关配置"""

    host: str = Field(alias="REDIS_HOST", default="127.0.0.1")
    port: int = Field(alias="REDIS_PORT", default=6379)
    password: str | None = Field(alias="REDIS_PASSWORD", default=None)
    db: int = Field(alias="REDIS_DB", default=0)

    @computed_field
    @property
    def url(self) -> str:
        auth = f":{self.password}@" if self.password else ""
        return f"redis://{auth}{self.host}:{self.port}/{self.db}"

class Settings(BaseSettings):
    app: AppSettings = Field(default_factory=AppSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    rag: RAGSettings = Field(default_factory=RAGSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if not self.app.debug and self.auth.jwt_secret_key == DEFAULT_INSECURE_JWT_SECRET:
            raise ValueError(
                "生产环境 (APP_DEBUG=false) 禁止使用默认弱 JWT_SECRET_KEY，请在环境变量中配置强随机密钥"
            )
        return self

# 项目启动直接初始化
settings = Settings()