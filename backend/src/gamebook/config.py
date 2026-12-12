"""Application settings.

Precedence (highest first): constructor arguments, environment variables
(``GAMEBOOK_*``, nested with ``__``), ``.env``, the YAML config file, defaults.
The YAML file is ``config.yaml`` in the working directory unless
``GAMEBOOK_CONFIG`` points elsewhere.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


#: The repository root (``backend/src/gamebook/config.py`` → ``../../..``).
REPO_ROOT = Path(__file__).resolve().parents[3]


def load_env_files() -> list[Path]:
    """Load ``.env`` (working directory, then the repository root) into the environment.

    LLM providers name the variable holding their key (``LLM_API_KEY``); keys never go in
    the database. Variables already set in the environment win. Returns the files read.
    """
    from dotenv import load_dotenv

    loaded = []
    for path in dict.fromkeys([Path.cwd() / ".env", REPO_ROOT / ".env"]):
        if path.is_file():
            load_dotenv(path, override=False)
            loaded.append(path)
    return loaded


def _config_file() -> Path:
    return Path(os.environ.get("GAMEBOOK_CONFIG", "config.yaml"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GAMEBOOK_",
        env_nested_delimiter="__",
        env_file=".env",
        extra="ignore",
    )

    data_dir: Path = Field(
        default=Path("data"), description="Directory for the database, checkpoints and exports."
    )
    database_url: str = Field(
        default="", description="SQLAlchemy URL. Defaults to <data_dir>/gamebook.db."
    )
    auto_migrate: bool = Field(
        default=True, description="Apply pending migrations when the server starts."
    )
    log_level: LogLevel = "INFO"
    log_json: bool = Field(default=False, description="Emit JSON log lines instead of text.")
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    sim_processes: int = Field(
        default=0,
        ge=0,
        description="Worker processes for bot batches; 0 = one per CPU core, 1 = in-process.",
    )
    frontend_dist: Path | None = Field(
        default=None, description="Built frontend to serve at '/'. Unset in development."
    )
    player_dist: Path | None = Field(
        default=None,
        description="The built standalone web player (frontend/dist-player); defaults to "
        "the folder next to frontend_dist, else the repository's.",
    )

    # ── OpenID Connect SSO (openWeightGym) ───────────────────────────────
    oidc_issuer: str | None = Field(
        default=None,
        description="OIDC issuer URL (e.g. https://auth.jpk.sh). Setting this enables SSO.",
    )
    oidc_client_id: str | None = Field(default=None, description="OIDC client ID (owg_...).")
    oidc_client_secret: str | None = Field(
        default=None, description="OIDC client secret (owgs_...)."
    )
    oidc_redirect_uri: str = Field(
        default="https://gamebook.jpk.sh/api/auth/callback",
        description="Registered OIDC redirect URI.",
    )
    oidc_post_logout_redirect_uri: str = Field(
        default="https://gamebook.jpk.sh/",
        description="Registered post-logout redirect URI.",
    )
    oidc_scopes: str = Field(
        default="openid profile email groups owg-models",
        description="Space-separated OIDC scopes to request.",
    )
    oidc_allowed_groups: list[str] = Field(
        default_factory=list,
        description="If non-empty, only users belonging to at least one listed group may sign in.",
    )
    oidc_admin_groups: list[str] = Field(
        default_factory=lambda: ["admin", "admins"],
        description="OIDC groups granted admin permissions.",
    )
    legacy_owner_username: str = Field(
        default="jpk",
        description="Username linked to pre-existing single-user data.",
    )
    owg_models_url: str = Field(
        default="http://10.77.10.42:8442/v1",
        description="openWeightGym model API base URL for owg-models access tokens.",
    )
    session_cookie_name: str = Field(default="gamebook_session")
    session_cookie_secure: bool = Field(default=True)
    session_max_age_days: int = Field(default=14, ge=1)

    @property
    def sso_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_issuer.strip())

    @property
    def sso_configured(self) -> bool:
        cid = (self.oidc_client_id or "").strip()
        return self.sso_enabled and bool(cid) and not cid.startswith("CHANGE_ME")

    def web_player_dist(self) -> Path:
        if self.player_dist is not None:
            return self.player_dist
        if self.frontend_dist is not None:
            return self.frontend_dist.parent / "dist-player"
        return Path(__file__).resolve().parents[3] / "frontend" / "dist-player"

    @model_validator(mode="after")
    def _default_database_url(self) -> "Settings":
        if not self.database_url:
            self.database_url = f"sqlite:///{self.data_dir / 'gamebook.db'}"
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls, yaml_file=_config_file()),
            file_secret_settings,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
