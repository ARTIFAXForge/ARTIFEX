import asyncio

from artifex.rag.contracts import FetchedDocument, SearchHit, utc_now
from artifex.rag.websearch.document_gate import gate_document
from artifex.rag.websearch.relevance import rerank_search_hits, select_fetch_hits


class FakeEmbeddings:
    async def embed(self, texts):
        result = []
        for text in texts:
            if text == "task" or "good" in text or "relevant" in text:
                result.append([1.0, 0.0])
            else:
                result.append([0.0, 1.0])
        return result


def _document(content: str) -> FetchedDocument:
    now = utc_now()
    return FetchedDocument("d1", "https://example.test", "https://example.test", "title", content, content, None, now, "text/plain", None, 200, "hash")


def test_embedding_rerank_filters_and_orders_hits():
    hits = (
        SearchHit("bad", "q", "bad", "https://bad.test", "https://bad.test", rank=1),
        SearchHit("good", "q", "good", "https://good.test", "https://good.test", rank=2),
    )
    ranked = asyncio.run(rerank_search_hits(hits, task_text="task", embedding_provider=FakeEmbeddings()))
    assert [hit.id for hit in ranked] == ["good", "bad"]
    assert ranked[0].metadata["local_relevance_score"] == 1.0


def test_document_gate_returns_only_relevant_top_chunks():
    result = asyncio.run(gate_document(_document("noise relevant noise"), task_text="task", embedding_provider=FakeEmbeddings(), min_score=0.5, top_k=1))
    assert result.accepted is True
    assert result.chunks == ("noise relevant noise",)


def test_document_gate_rejects_low_relevance_content():
    result = asyncio.run(gate_document(_document("noise"), task_text="task", embedding_provider=FakeEmbeddings(), min_score=1.1))
    assert result.accepted is False
    assert result.chunks == ()


def test_recruitment_fetch_budget_prefers_career_and_job_platform_sources():
    hits = tuple(
        SearchHit(str(index), "q", title, url, url, rank=index, metadata={"local_relevance_score": score})
        for index, (title, url, score) in enumerate(
            (
                ("CSDN", "https://blog.csdn.net/a", 0.99),
                ("ByteDance", "https://jobs.bytedance.com/a", 0.60),
                ("NCSS", "https://www.ncss.cn/jobs/a", 0.70),
                ("Maimai", "https://maimai.cn/job/a", 0.95),
            ),
            start=1,
        )
    )
    selected = select_fetch_hits(hits, top_k=3, recruitment_task=True)
    assert [hit.metadata["recruitment_source_type"] for hit in selected] == [
        "company_career",
        "recruitment_platform",
        "professional_content",
    ]
