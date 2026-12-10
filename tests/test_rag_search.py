"""RAG citation and abstention tests without Postgres or an embedding service."""

from __future__ import annotations

import asyncio
from pathlib import Path

from claw.config import Settings
from claw.llm.testing import DeterministicEmbedder, deterministic_embedding
from claw.tools.base import ToolContext
from claw.tools.rag import rag_search


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(settings=Settings(workspace=tmp_path), auto_approve=True)


def _fake_services(monkeypatch, rows):
    from claw import db, llm

    monkeypatch.setattr(llm, "LLMClient", DeterministicEmbedder)
    monkeypatch.setattr(db, "query", lambda sql, params=None: rows)


def test_rag_search_returns_typed_citations(tmp_path: Path, monkeypatch):
    rows = [
        {
            "chunk_id": 11,
            "path": "uploads/policy.md",
            "filename": "policy.md",
            "chunk_index": 2,
            "content": "Discounts are capped at 10 percent.",
            "score": 0.82,
        },
        {
            "chunk_id": 12,
            "path": "uploads/other.md",
            "filename": "other.md",
            "chunk_index": 0,
            "content": "An unrelated weak match.",
            "score": 0.10,
        },
    ]
    _fake_services(monkeypatch, rows)

    result = asyncio.run(rag_search(_ctx(tmp_path), "discount limit"))
    assert result.ok is True
    assert result.data["abstained"] is False
    assert result.data["count"] == 1
    assert result.data["best_score"] == 0.82
    citation = result.data["citations"][0]
    assert citation == {
        "document": "policy.md",
        "path": "uploads/policy.md",
        "chunk_id": 11,
        "chunk_index": 2,
        "score": 0.82,
    }
    assert "Discounts are capped" in result.output
    assert "unrelated weak match" not in result.output


def test_rag_search_abstains_below_threshold(tmp_path: Path, monkeypatch):
    rows = [
        {
            "chunk_id": 11,
            "path": "uploads/policy.md",
            "filename": "policy.md",
            "chunk_index": 2,
            "content": "A weak nearest match.",
            "score": 0.12,
        }
    ]
    _fake_services(monkeypatch, rows)

    result = asyncio.run(rag_search(_ctx(tmp_path), "unrelated question"))
    assert result.ok is True
    assert result.data["abstained"] is True
    assert result.data["citations"] == []
    assert result.data["best_score"] == 0.12
    assert "does not cover" in result.output
    assert "weak nearest match" not in result.output


def test_rag_search_abstains_on_empty_knowledge_base(tmp_path: Path, monkeypatch):
    _fake_services(monkeypatch, [])
    result = asyncio.run(rag_search(_ctx(tmp_path), "anything"))
    assert result.ok is True
    assert result.data["abstained"] is True
    assert result.data["best_score"] == 0.0


def test_deterministic_embedding_is_repeatable_and_normalized():
    first = deterministic_embedding("cold vaccine storage")
    second = deterministic_embedding("cold vaccine storage")
    assert first == second
    assert len(first) == 384
    assert abs(sum(value * value for value in first) - 1.0) < 1e-9
    assert first != deterministic_embedding("unrelated text")
