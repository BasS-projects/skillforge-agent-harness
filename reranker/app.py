"""Reranker sidecar: scores document relevance using a cross-encoder model.

Exposes a single POST /rerank endpoint. Does not fetch, summarize, or generate.
"""

import os
from typing import List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sentence_transformers import CrossEncoder

RERANKER_MODEL = os.environ.get("RERANKER_MODEL", "BAAI/bge-reranker-base")

app = FastAPI(title="reranker")

model = None

@app.on_event("startup")
def load_model():
    global model
    try:
        model = CrossEncoder(RERANKER_MODEL)
        print(f"Loaded reranker model: {RERANKER_MODEL}")
    except Exception as exc:
        print(f"Failed to load reranker model: {exc}")

class Document(BaseModel):
    id: str
    url: str = ""
    title: str = ""
    text: str

class RerankRequest(BaseModel):
    query: str
    documents: List[Document]
    top_k: int = 4

class ScoredDocument(BaseModel):
    id: str
    score: float

class RerankResponse(BaseModel):
    results: List[ScoredDocument]

@app.get("/health")
def health():
    if model is None:
        return {"status": "error", "model": RERANKER_MODEL}
    return {"status": "ok", "model": RERANKER_MODEL}

@app.post("/rerank", response_model=RerankResponse)
def rerank(req: RerankRequest):
    if model is None:
        raise HTTPException(status_code=503, detail="Model not loaded")

    if not req.documents:
        return RerankResponse(results=[])

    pairs = [[req.query, doc.text] for doc in req.documents]
    scores = model.predict(pairs)

    scored_docs = [
        ScoredDocument(id=doc.id, score=float(score))
        for doc, score in zip(req.documents, scores)
    ]

    scored_docs.sort(key=lambda x: x.score, reverse=True)

    return RerankResponse(results=scored_docs[:req.top_k])
