from pathlib import Path
from pydantic import SecretStr
from pydantic import AliasChoices, Field, computed_field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict

# 以当前文件为基准，找向上2级的父目录，也就是项目的根目录
APP_ROOT = Path(__file__).resolve().parents[2]

class EnvSettings(BaseSettings):
    """公共settings，配置.env文件位置"""
    model_config = SettingsConfigDict(
        env_file=(APP_ROOT / ".env",),
        env_file_encoding="utf-8",
        extra="ignore",  # settings中未定义的字段被忽略
    )

class AppSettings(EnvSettings):
    """应用相关设置"""
    name: str = Field(alias="APP_NAME")
    host: str = Field(alias="APP_HOST", default="127.0.0.1")
    port: int = Field(alias="APP_PORT", default=8008)
    debug: bool = Field(alias="APP_DEBUG", default=True, description="是否开启FastAPI的DEBUG模式")
    cors_origins: list[str] = Field(
        alias="APP_CORS_ORIGINS",
        default=["http://127.0.0.1:5175", "http://localhost:5175"],
    )

class DatabaseSettings(EnvSettings):
    """数据库相关设置"""
    host: str = Field(alias="DB_HOST", default="127.0.0.1")
    port: int = Field(alias="DB_PORT", default=5433)
    name: str = Field(alias="DB_NAME", default="insurance")
    user: str = Field(alias="DB_USER", default="admin")
    password: str = Field(alias="DB_PASSWORD", default="admin123")
    echo: bool = Field(alias="DB_ECHO", default=False)
    pool_size: int = Field(alias="DB_POOL_SIZE", default=5)
    max_overflow: int = Field(alias="DB_MAX_OVERFLOW", default=10)
    pool_timeout: int = Field(alias="DB_POOL_TIMEOUT", default=30)
    pool_recycle: int = Field(alias="DB_POOL_RECYCLE", default=1800)

    def build_url(self, scheme: str):
        # 自动拼接URL路径
        return PostgresDsn.build(
            scheme=scheme,  # url路径前缀---协议效验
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
    def checkpoint_url(self) -> str:
        # 自动拼接URL路径
        return self.build_url("postgresql")

class LLMSettings(EnvSettings):
    """模型相关配置"""
    api_key: str = Field(validation_alias=AliasChoices("LLM_API_KEY", "API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"))
    chat_model: str = Field(validation_alias=AliasChoices("CHAT_MODEL", "MODEL"),)
    intent_model: str = Field(validation_alias=AliasChoices("INTENT_MODEL", "CHAT_MODEL", "MODEL"))
    judge_model: str = Field(validation_alias=AliasChoices("JUDGE_MODEL", "CHAT_MODEL", "MODEL"))
    provider: str = Field(alias="LLM_PROVIDER", default="openai")
    base_url: str | None = Field(alias="LLM_BASE_URL", default=None)


class LoggingSettings(EnvSettings):
    """日志相关配置"""
    level: str = Field(alias="LOGGING_LEVEL", default="INFO") # 可选值：DEBUG、INFO、WARNING、ERROR、CRITICAL

class RAGSettings(EnvSettings):
    """RAG相关配置"""
    mineru_token: SecretStr | None = Field(alias="MINERU_TOKEN", default=None)
    milvus_host: str = Field(alias="MILVUS_HOST", default="127.0.0.1")
    milvus_port: int = Field(alias="MILVUS_PORT", default=19531)
    milvus_collection: str = Field(alias="MILVUS_COLLECTION", default="insurance_collection")
    # 下面向量模型二选一，确保在向量入库和向量检索时一致就行
    ollama_base_url: str = Field(alias="OLLAMA_BASE_URL", default="http://127.0.0.1:11434")
    embedding_model: str = Field(alias="OLLAMA_EMBEDDING_MODEL", default="qwen3-embedding:0.6b")
    embedding_dimensions: int = Field(alias="EMBEDDING_DIMENSIONS", default=1024)
    # dashscope_api_key: str = Field(alias="DASHSCOPE_API_KEY")
    # dashscope_base_url: str = Field(alias="DASHSCOPE_BASE_URL")
    # embedding_model:str = Field(alias='DASHSCOPE_EMBEDDING_MODEL')

    # 精排模型
    reranker_base_url: str = Field(alias="RERANKER_BASE_URL")
    reranker_model: str = Field(alias="RERANKER_MODEL")
    reranker_api_key: SecretStr = Field(alias="RERANKER_API_KEY")


    @computed_field
    @property
    def milvus_url(self) -> str:
        return f"http://{self.milvus_host}:{self.milvus_port}"
    

class AuthSettings(EnvSettings):
    """登录和JWT配置"""
    jwt_secret:SecretStr=Field(alias='JWT_SECRET')
    jwt_algorithm:str = Field(alias="JWT_ALGORITHM",default='HS256')

    access_token_expire_minutes:int = Field(alias="JWT_ACCESS_EXPIRE_MINUTES",default=60*24)
    refresh_token_expire_days:int = Field(alias="JWT_REFRESH_EXPIRE_DAYS",default=7)

    cookie_secure:bool = Field(alias="AUTH_COOKIE_SECURE",default=False)

class LangfuseSettings(EnvSettings):
    enabled: bool = Field(alias="LANGFUSE_TRACING_ENABLED", default=False)
    public_key: str | None = Field(alias="LANGFUSE_PUBLIC_KEY", default=None)
    secret_key: SecretStr | None = Field(alias="LANGFUSE_SECRET_KEY", default=None)
    base_url: str = Field(alias="LANGFUSE_BASE_URL", default="https://cloud.langfuse.com")
    environment: str = Field(alias="LANGFUSE_TRACING_ENVIRONMENT", default="local-dev")
    timeout: int = Field(alias="LANGFUSE_TIMEOUT", default=20)

class Settings(BaseSettings):
    app: AppSettings = Field(default_factory=AppSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    rag: RAGSettings = Field(default_factory=RAGSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    langfuse: LangfuseSettings = Field(default_factory=LangfuseSettings)

# 项目启动直接初始化
settings = Settings()
