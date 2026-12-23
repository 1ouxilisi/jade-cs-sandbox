"""BM25 政策检索 + 引用回传 + 分数阈值拒答。

用 jieba 分词 + rank_bm25，纯离线可复现；阈值用来拦截「知识库里没有依据」的问题。
"""
from __future__ import annotations

import re

import jieba
from rank_bm25 import BM25Okapi

STOP = set("的 了 吗 呢 啊 吧 是 我 你 他 她 它 有 在 就 都 也 还 要 请问 一下 这个 那个".split())
_PUNCT = re.compile(r"[\s，。！？、；：,.!?;:（）()\[\]【】“”\"'·\-–—]+")


def tokenize(text: str) -> list[str]:
    text = _PUNCT.sub(" ", text.lower())
    return [w for w in jieba.lcut(text) if w.strip() and w not in STOP]


class Retriever:
    def __init__(self, docs: list[dict]):
        self.docs = docs
        self._tokens = [tokenize(d["title"] + " " + d["text"]) for d in docs]
        self._bm25 = BM25Okapi(self._tokens)

    def search(self, query: str, k: int = 3) -> list[dict]:
        q = tokenize(query)
        if not q:
            return []
        scores = self._bm25.get_scores(q)
        ranked = sorted(zip(self.docs, scores), key=lambda x: x[1], reverse=True)[:k]
        return [{"id": d["id"], "title": d["title"], "text": d["text"], "score": round(float(s), 3)}
                for d, s in ranked]

    def retrieve(self, query: str, threshold: float = 1.0, k: int = 3):
        """命中返回 (hits, True)；最高分低于阈值返回 ([], False) 表示应拒答。"""
        hits = self.search(query, k)
        if not hits or hits[0]["score"] < threshold:
            return [], False
        return [h for h in hits if h["score"] >= threshold], True