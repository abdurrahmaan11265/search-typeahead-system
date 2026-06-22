from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter()


class SearchRequest(BaseModel):
    query: str


@router.post("/search")
async def search(req: SearchRequest, request: Request):
    """Submit a search. Per the spec this returns a dummy response; the side effects are
    (1) enqueue a count increment via the batch writer, (2) record a trending event."""
    state = request.app.state.app
    query = req.query.lower().strip()
    if query:
        await state.batch_writer.record(query)
        await state.trending.record(query)
    return {"message": "Searched", "query": query}
