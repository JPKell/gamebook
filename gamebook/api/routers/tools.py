"""Editor tooling endpoints."""

from fastapi import APIRouter

from gamebook.api.deps import DatabaseDep
from gamebook.schemas.analysis import GbxCheckIn, GbxCheckOut
from gamebook.services import gbx_tools

router = APIRouter(tags=["tools"])


@router.post("/gbx/check", response_model=GbxCheckOut)
async def check_gbx(data: GbxCheckIn, db: DatabaseDep) -> GbxCheckOut:
    """Check an expression in context; returns diagnostics, English and odds."""
    return await db.run(lambda s: gbx_tools.check(s, data))
