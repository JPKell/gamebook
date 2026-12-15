"""Prose versions, review, the writing queue and generation jobs."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from gamebook.api.deps import DatabaseDep
from gamebook.api.routers.playtest import RunnerDep
from gamebook.schemas.playtest import JobOut
from gamebook.schemas.writing import (
    ActGenerateIn,
    ApproveIn,
    ContextOut,
    GenerateIn,
    NodeProse,
    PipelineRunOut,
    ProseCreate,
    ProseOut,
    QueueOut,
    RejectIn,
)
from gamebook.services import writing as svc

router = APIRouter(tags=["writing"])


class SummaryIn(BaseModel):
    summary: str = Field(max_length=2000)


@router.get("/books/{book_id}/writing-queue", response_model=QueueOut)
async def get_queue(book_id: str, db: DatabaseDep) -> QueueOut:
    """Every text variant in canonical order with its prose status."""
    return await db.run(lambda s: svc.queue(s, book_id))


@router.get("/nodes/{node_id}/prose", response_model=NodeProse)
async def get_node_prose(node_id: str, db: DatabaseDep) -> NodeProse:
    return await db.run(lambda s: svc.node_prose(s, node_id))


@router.get("/variants/{variant_id}/context", response_model=ContextOut)
async def get_context(variant_id: str, db: DatabaseDep) -> ContextOut:
    """What the writer will see for this variant, with token estimates."""
    return await db.run(lambda s: svc.context(s, variant_id))


@router.post("/variants/{variant_id}/prose", response_model=ProseOut, status_code=201)
async def write_prose(variant_id: str, data: ProseCreate, db: DatabaseDep) -> ProseOut:
    return await db.run(lambda s: ProseOut.model_validate(svc.write_prose(s, variant_id, data)))


@router.post("/prose/{prose_id}/approve", response_model=ProseOut)
async def approve(prose_id: str, data: ApproveIn, db: DatabaseDep) -> ProseOut:
    return await db.run(lambda s: ProseOut.model_validate(svc.approve(s, prose_id, data)))


@router.post("/prose/{prose_id}/reject", response_model=ProseOut)
async def reject(prose_id: str, data: RejectIn, db: DatabaseDep) -> ProseOut:
    return await db.run(lambda s: ProseOut.model_validate(svc.reject(s, prose_id, data)))


@router.put("/prose/{prose_id}/summary", response_model=ProseOut)
async def put_summary(prose_id: str, data: SummaryIn, db: DatabaseDep) -> ProseOut:
    return await db.run(lambda s: ProseOut.model_validate(svc.update_summary(s, prose_id, data.summary)))


@router.post("/variants/{variant_id}/generate", response_model=JobOut, status_code=201)
async def generate(variant_id: str, data: GenerateIn, db: DatabaseDep, runner: RunnerDep) -> JobOut:
    """Run writer → critic → editor for one variant (a background job)."""
    return await db.run(lambda s: JobOut.model_validate(svc.start_variant(s, runner, variant_id, data)))


@router.post("/acts/{act_id}/generate", response_model=JobOut, status_code=201)
async def generate_act(act_id: str, data: ActGenerateIn, db: DatabaseDep, runner: RunnerDep) -> JobOut:
    """Write an act's sections in canonical order (a background job)."""
    return await db.run(lambda s: JobOut.model_validate(svc.start_act(s, runner, act_id, data)))


@router.get("/pipeline-runs/{run_id}", response_model=PipelineRunOut)
async def get_run(run_id: str, db: DatabaseDep) -> PipelineRunOut:
    return await db.run(lambda s: PipelineRunOut.model_validate(svc.pipeline_run(s, run_id)))
