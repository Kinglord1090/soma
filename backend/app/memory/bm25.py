"""BM25 keyword ranking, used to find relevant skills and retrospects without embeddings."""
import math
import re
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


@dataclass
class Doc:
    id: str
    text: str
    tags: list[str]


class BM25Index:
    K1 = 1.5
    B = 0.75

    def __init__(self, docs: list[Doc]) -> None:
        self.docs = docs
        self.tokenized = [tokenize(d.text) for d in docs]
        self.doc_len = [len(t) for t in self.tokenized]
        self.avg_len = sum(self.doc_len) / len(self.doc_len) if self.doc_len else 0
        self.df: dict[str, int] = {}
        for tokens in self.tokenized:
            for term in set(tokens):
                self.df[term] = self.df.get(term, 0) + 1
        self.n = len(docs)

    def _idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5))

    def search(self, query: str, tags: list[str] | None = None, top_k: int = 5) -> list[tuple[Doc, float]]:
        q_terms = tokenize(query)
        scores = []
        for i, doc in enumerate(self.docs):
            if tags and not set(tags) & set(doc.tags):
                continue
            tokens = self.tokenized[i]
            tf: dict[str, int] = {}
            for t in tokens:
                tf[t] = tf.get(t, 0) + 1
            score = 0.0
            for term in q_terms:
                if term not in tf:
                    continue
                idf = self._idf(term)
                num = tf[term] * (self.K1 + 1)
                den = tf[term] + self.K1 * (1 - self.B + self.B * self.doc_len[i] / (self.avg_len or 1))
                score += idf * num / den
            if score > 0:
                scores.append((doc, score))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]
