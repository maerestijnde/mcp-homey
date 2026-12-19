from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class HomeyMCPConfig(BaseSettings):
    # Homey configuratie
    homey_local_address: str = "YOUR_HOMEY_IP"  # User must set this
    homey_local_token: SecretStr = SecretStr("your-token-here")  # User must set this
    homey_use_https: bool = True  # Use HTTPS for local API by default
    homey_verify_ssl: bool = False  # Homey exposes self-signed certs, disable verify unless custom cert provided

    # Server configuratie
    log_level: str = "INFO"
    cache_ttl: int = 300  # 5 minuten cache
    request_timeout: int = 30

    # Development settings
    offline_mode: bool = False  # Skip Homey connection voor testing
    demo_mode: bool = False  # Gebruik mock data

    # Homey Schedules (beta API)
    schedules_enabled: bool = True
    schedules_allow_debug_time: bool = False  # simulate_schedule moves the clock of EVERY schedule in the house

    model_config = {
        "env_file": [
            ".env",  # Current directory
            str(Path(__file__).parent.parent.parent / ".env"),  # Project root
        ],
        "case_sensitive": False,
    }


def get_config() -> HomeyMCPConfig:
    return HomeyMCPConfig()
