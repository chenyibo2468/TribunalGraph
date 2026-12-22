import pytest

from tribunal_graph.config import ROOT
from tribunal_graph.rag import hybrid_retriever as hybrid
from tribunal_graph.rag.chunker import chunk_directory


@pytest.mark.parametrize("fallback", [False, True])
def test_corpus(monkeypatch, fallback):
    if fallback:
        monkeypatch.setattr(hybrid, "lcut", None)
    folder = ROOT / "data/corpus"
    chunks = chunk_directory(folder)
    assert all(c.doc_id and c.title and c.section and c.source_path and c.content for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    r = hybrid.HybridRetriever(folder)
    assert len(r.list_documents()) == 3
    assert sum(d["chunk_count"] for d in r.list_documents()) == len(chunks)
    for query, expected, term in [("44.8 万 / 周均工时", "doc01#c02", "44.8"),
                                  ("智剪 22 周 42,000 元", "doc02#c02", "42,000"),
                                  ("单卡 RTX 4090 70B", "doc03#c02", "70B")]:
        hit = r.search(query, 1)[0]
        assert hit.chunk_id == expected and term in hit.snippet
        assert hit.vec_score > 0 and 0 < hit.rrf_score <= 2 / 61
    assert r.search("  ") == []


def test_reload(tmp_path):
    r = hybrid.HybridRetriever(tmp_path)
    assert r.search("项目") == []
    (tmp_path / "项目.txt").write_text("# 项目\n## 进度\n### 记录\n" + "样本" * 500, encoding="utf8")
    r.reload()
    assert r.search("样本")[0].section == "项目 / 进度 / 记录"
    chunks = chunk_directory(tmp_path)
    assert len(chunks) == 3 and chunks[0].content[-60:] == chunks[1].content[:60]
