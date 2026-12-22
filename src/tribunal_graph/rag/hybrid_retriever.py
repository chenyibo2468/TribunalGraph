import logging
import re
from collections import Counter
from pathlib import Path

from rank_bm25 import BM25Okapi
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..schemas import RagHit
from .chunker import chunk_directory

log = logging.getLogger(__name__)
try:
    from jieba import lcut
except Exception:
    lcut = None


def tokenize(text):
    text = text.lower()
    if lcut:
        return [w for w in lcut(text) if any(c.isalnum() for c in w)]
    words = re.findall(r"[a-z0-9]+", text)
    for run in re.findall(r"[一-鿿]+", text):
        words.extend(run)
        words.extend(run[i:i + 2] for i in range(len(run) - 1))
    return words


class HybridRetriever:
    def __init__(self, corpus_dir: Path, *, embeddings=None):
        self.corpus_dir = Path(corpus_dir)
        self.embeddings = embeddings
        self.reload()

    def reload(self):
        chunks = chunk_directory(self.corpus_dir)
        texts = [f"{c.section} {c.content}" for c in chunks]
        bm25 = vectorizer = matrix = None
        if texts:
            tokens = [tokenize(t) for t in texts]
            if any(tokens):
                bm25 = BM25Okapi(tokens)
            if self.embeddings:
                matrix = self.embeddings.embed_documents(texts)
            else:
                vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
                matrix = vectorizer.fit_transform(texts)
        self._index = chunks, bm25, vectorizer, matrix

    def list_documents(self):
        chunks = self._index[0]
        counts = Counter(c.doc_id for c in chunks)
        return list({c.doc_id: dict(doc_id=c.doc_id, title=c.title, source_path=c.source_path,
                                    chunk_count=counts[c.doc_id]) for c in chunks}.values())

    def search(self, query: str, top_k: int = 5) -> list[RagHit]:
        chunks, bm25, vectorizer, matrix = self._index
        if not query.strip() or not chunks:
            log.warning("RAG skipped", extra={"reason": "empty_corpus" if not chunks else "empty_query"})
            return []
        q = [self.embeddings.embed_query(query)] if self.embeddings else vectorizer.transform([query])
        vec = cosine_similarity(q, matrix)[0]
        lex = bm25.get_scores(tokenize(query)) if bm25 else [0] * len(chunks)
        # Use the other signal to resolve ties (notably zero IDF on small corpora).
        scores = [0.0] * len(chunks)
        for primary, secondary in ((lex, vec), (vec, lex)):
            order = sorted(range(len(chunks)), key=lambda i: (-primary[i], -secondary[i]))
            for rank, i in enumerate(order, 1):
                scores[i] += 1 / (60 + rank)
        order = sorted(range(len(chunks)), key=lambda i: (-scores[i], -vec[i]))
        hits = []
        for i in order[:max(top_k, 0)]:
            c = chunks[i]
            hits.append(RagHit(doc_id=c.doc_id, title=c.title, section=c.section,
                               chunk_id=c.chunk_id, source_path=c.source_path, snippet=c.content,
                               bm25_score=lex[i], vec_score=vec[i], rrf_score=scores[i]))
        return hits

    retrieve = search
