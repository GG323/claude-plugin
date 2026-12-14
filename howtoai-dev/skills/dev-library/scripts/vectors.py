"""Meaning vectors: the local all-MiniLM-L6-v2 model through chromadb's ONNX runner, stored in the SQLite store.

Only parts with a card get a vector. A card whose text did not change keeps its vector, so an update
embeds only new and changed cards. DEV_LIBRARY_EMBEDDER=hash swaps in a tiny word-hash embedder for
tests; it is never used for a real index.
"""

import hashlib
import math
import os
import re

DIM = 384
BATCH = 64


class Embedder:
    def __init__(self):
        self.kind = os.environ.get("DEV_LIBRARY_EMBEDDER", "minilm")
        self._fn = None
        self.error = None
        if self.kind == "minilm":
            try:
                from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
                self._fn = DefaultEmbeddingFunction()
            except Exception as e:  # noqa: BLE001 - reported, search falls back to keywords
                self.error = f"{type(e).__name__}: {str(e)[:120]}"

    @property
    def ok(self):
        return self.kind == "hash" or self._fn is not None

    def embed(self, texts):
        if self.kind == "hash":
            return [_hash_vec(t) for t in texts]
        out = []
        for i in range(0, len(texts), BATCH):
            for v in self._fn(texts[i:i + BATCH]):
                out.append(_norm([float(x) for x in v]))
        return out


def _hash_vec(text):
    v = [0.0] * DIM
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
    return _norm(v)


def _norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def pack(v):
    import array
    return array.array("f", v).tobytes()


def update(store, embedder):
    """Embed every card that is new or changed; drop vectors of parts without a card. Returns counts."""
    db = store.db
    have = {i: h for i, h in db.execute("SELECT id, hash FROM vecs")}
    todo, keep = [], set()
    has_summaries = db.execute("SELECT 1 FROM sqlite_master WHERE name='summaries'").fetchone()
    sql = ("SELECT p.id, p.card, s.text, s.terms FROM parts p LEFT JOIN summaries s ON s.id = p.id AND s.type = 'card' "
           "WHERE p.card IS NOT NULL AND p.card <> ''" if has_summaries else
           "SELECT id, card, NULL, NULL FROM parts WHERE card IS NOT NULL AND card <> ''")
    for pid, card, summ, terms in db.execute(sql):
        if summ:  # the business summary first: the model reads only about the first 256 word pieces
            card = f"{summ} Also called: {terms or ''}\n{card}"
        h = hashlib.sha1(card.encode("utf-8", "replace")).hexdigest()
        keep.add(pid)
        if have.get(pid) != h:
            todo.append((pid, h, card[:1500]))
    stale = [i for i in have if i not in keep]
    for i in range(0, len(stale), 500):
        chunk = stale[i:i + 500]
        db.execute(f"DELETE FROM vecs WHERE id IN ({','.join('?' * len(chunk))})", chunk)
    if not embedder.ok:
        return {"embedded": 0, "reused": len(have) - len(stale), "removed": len(stale), "pending": len(todo),
                "error": embedder.error}
    for i in range(0, len(todo), 512):
        batch = todo[i:i + 512]
        vecs = embedder.embed([t for _, _, t in batch])
        db.executemany("INSERT OR REPLACE INTO vecs(id, hash, v) VALUES(?,?,?)",
                       [(pid, h, pack(v)) for (pid, h, _), v in zip(batch, vecs)])
    return {"embedded": len(todo), "reused": len(keep) - len(todo), "removed": len(stale)}


def load(store):
    """(ids, matrix) for search; the matrix is a numpy array when numpy is present, else a list of lists."""
    rows = store.db.execute("SELECT id, v FROM vecs").fetchall()
    ids = [r[0] for r in rows]
    try:
        import numpy as np
        if not rows:
            return ids, np.zeros((0, DIM), dtype="float32")
        return ids, np.frombuffer(b"".join(r[1] for r in rows), dtype="float32").reshape(len(rows), -1)
    except ImportError:
        import array
        mats = []
        for r in rows:
            a = array.array("f")
            a.frombytes(r[1])
            mats.append(list(a))
        return ids, mats


def nearest(ids, mat, qvec, k):
    try:
        import numpy as np
        if len(ids) == 0:
            return []
        scores = mat @ np.asarray(qvec, dtype="float32")
        top = np.argsort(-scores)[:k]
        return [(ids[i], float(scores[i])) for i in top]
    except ImportError:
        scored = sorted(((sum(a * b for a, b in zip(row, qvec)), i) for i, row in enumerate(mat)), reverse=True)[:k]
        return [(ids[i], s) for s, i in scored]
