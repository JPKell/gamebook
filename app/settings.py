"""Gamebook Studio settings (suite-standards/docs/config.md)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from suite_common.settings import SuiteSettings


class Settings(SuiteSettings):
    sim_processes: int = Field(
        default=0,
        ge=0,
        alias="GAMEBOOK_SIM_PROCESSES",
        description="Worker processes for bot batches; 0 = one per CPU core, 1 = in-process.",
    )
    web_dir: Path | None = Field(
        default=None,
        alias="GAMEBOOK_WEB_DIR",
        description="Built studio SPA directory (defaults to web/dist next to repo root).",
    )
    player_dist: Path | None = Field(
        default=None,
        alias="GAMEBOOK_PLAYER_DIST",
        description="Built standalone offline web player directory (defaults to web/dist-player).",
    )

    def studio_web_dir(self) -> Path:
        if self.web_dir is not None:
            return self.web_dir
        return Path(__file__).resolve().parent.parent / "web" / "dist"

    def web_player_dist(self) -> Path:
        if self.player_dist is not None:
            return self.player_dist
        if self.web_dir is not None:
            return self.web_dir.parent / "dist-player"
        return Path(__file__).resolve().parent.parent / "web" / "dist-player"
