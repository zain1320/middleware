from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ProjectX / TopstepX
    PROJECTX_USERNAME: str
    PROJECTX_API_KEY: SecretStr
    PROJECTX_API_BASE: str = "https://api.topstepx.com"
    PROJECTX_USER_HUB: str = "https://rtc.topstepx.com/hubs/user"
    PROJECTX_MARKET_HUB: str = "https://rtc.topstepx.com/hubs/market"
    ACCOUNT_NAME_FILTER: str = ""

    # Webhook auth
    WEBHOOK_SECRET: SecretStr
    BIND_HOST: str = "127.0.0.1"
    BIND_PORT: int = 8000

    # Risk (Topstep $50K combine defaults)
    ACCOUNT_STARTING_BALANCE: float = 50000.0
    PROFIT_TARGET: float = 3000.0
    MAX_DRAWDOWN: float = 2000.0
    DAILY_LOSS_LIMIT: float = 1000.0
    RISK_PER_TRADE_PCT: float = 0.5
    MAX_TRADES_PER_DAY: int = 5
    MAX_POSITION_SIZE: int = 1

    # Defaults applied when alert omits values
    DEFAULT_SYMBOL_ROOT: str = "ENQ"
    DEFAULT_SL_TICKS: int = 40
    DEFAULT_TP_TICKS: int = 80

    # Operational
    DRY_RUN: bool = True
    KILL_SWITCH_FILE: str = "KILL_SWITCH"
    DATABASE_URL: str = "sqlite:///./trade_engine.db"
    LOG_LEVEL: str = "INFO"
    ENFORCE_TV_IP_ALLOWLIST: bool = False
