"""Process-specific settings. Never load or merge credential files implicitly."""
import os
import sys
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CA_PATH = Path(r"C:\Program Files\TeamFund\Trust\mysql80-ca.pem")
LOCAL_ROOT = Path(r"C:\Users\yaswi\all my projects\team-fund-management")
TARGETS = {
    ("development", "web"): ("teamfund_dev", "teamfund_app"),
    ("development", "migration"): ("teamfund_dev", "teamfund_migrator"),
    ("test", "web"): ("teamfund_test", "teamfund_test_user"),
    ("test", "migration"): ("teamfund_test", "teamfund_test_migrator"),
}


def local_workstation() -> bool:
    return (
        sys.platform == "win32"
        and Path(__file__).resolve().parents[2] == LOCAL_ROOT
        and Path(sys.prefix).resolve() == LOCAL_ROOT / ".venv-312"
        and not any(key in os.environ for key in (
            "CI", "GITHUB_ACTIONS", "TF_BUILD", "JENKINS_URL", "SSH_CONNECTION",
            "SSH_CLIENT", "GITLAB_CI", "BUILDKITE",
        ))
        and not os.getenv("SESSIONNAME", "").upper().startswith("RDP")
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(frozen=True, hide_input_in_errors=True)
    app_env: Literal["development", "test", "ci", "staging", "production", "remote"] = "development"
    business_timezone: Literal["Asia/Kolkata"] = "Asia/Kolkata"
    live_payments_enabled: bool = False
    live_lending_enabled: bool = False
    db_enabled: bool = False
    db_host: Literal["127.0.0.1"] = "127.0.0.1"
    db_port: int = 3306
    db_name: str = ""
    db_user: str = ""
    db_password: SecretStr = SecretStr("")
    synthetic_data_only: bool = False
    local_tls_exception: bool = False

    @model_validator(mode="after")
    def validate_policy(self):
        if self.live_payments_enabled or self.live_lending_enabled:
            raise ValueError("Live integrations are disabled")
        if self.db_port != 3306:
            raise ValueError("Unexpected database port")
        if self.local_tls_exception and not self.db_enabled:
            raise ValueError("TLS exception requires explicit database opt-in")
        if self.db_enabled:
            if not {"app_env", "db_host", "db_port"} <= self.model_fields_set:
                raise ValueError("Explicit environment and database endpoint required")
            if self.app_env not in ("development", "test") or not self.synthetic_data_only:
                raise ValueError("This build supports only local synthetic databases")
            if not self.db_password.get_secret_value().strip():
                raise ValueError("Database credentials missing")
            if self.local_tls_exception and not local_workstation():
                raise ValueError("TLS exception outside approved workstation")
        return self

    def require_target(self, role: Literal["web", "migration"]) -> None:
        if not self.db_enabled or TARGETS.get((self.app_env, role)) != (self.db_name, self.db_user):
            raise ValueError("Database disabled or wrong database/account pair")
