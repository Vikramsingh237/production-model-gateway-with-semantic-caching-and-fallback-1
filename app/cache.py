import hashlib
import math
import re
import time
from collections import Counter


_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def canonical_text(messages: list) -> str:
    return "\n".join(
        f"{getattr(message, 'role', 'user')}:{getattr(message, 'content', str(message))}"
        for message in messages
    ).strip().lower()


def embed(text: str) -> dict[str, float]:
    """Build a lightweight hashed character/word bag for local semantic matching."""
    words = _TOKEN_RE.findall(text.lower())
    counts: Counter[str] = Counter()
    for word in words:
        counts[word] += 1
        for size in (3, 4):
            for index in range(len(word) - size + 1):
                grams = word[index:index + size]
                bucket = hashlib.sha1(grams.encode()).hexdigest()[:8]
                counts[f"g:{bucket}"] += 1
    norm = math.sqrt(sum(value * value for value in counts.values()))
    return {key: value / norm for key, value in counts.items()} if norm else {}


def cosine(left: dict[str, float], right: dict[str, float]) -> float:
    if not left or not right:
        return 0.0
    smaller, larger = (left, right) if len(left) <= len(right) else (right, left)
    return sum(value * larger.get(key, 0.0) for key, value in smaller.items())


class SemanticCache:
    def __init__(self, threshold: float = 0.88, ttl_seconds: int = 3600):
        self.threshold = threshold
        self.ttl_seconds = ttl_seconds
        self._entries: dict[str, tuple[dict[str, float], float, dict, str]] = {}

    def get(self, text: str, scope: str = "default") -> dict | None:
        now = time.monotonic()
        vector = embed(text)
        best_key: str | None = None
        best_score = -1.0
        for key, (cached_vector, expires_at, response, cached_scope) in list(self._entries.items()):
            if expires_at <= now:
                del self._entries[key]
                continue
            if cached_scope != scope:
                continue
            score = cosine(vector, cached_vector)
            if score > best_score:
                best_key, best_score = key, score
        if best_key is not None and best_score >= self.threshold:
            return self._entries[best_key][2]
        return None

    def put(self, text: str, response: dict, scope: str = "default") -> None:
        key = hashlib.sha256(f"{scope}\0{text}".encode()).hexdigest()
        self._entries[key] = (embed(text), time.monotonic() + self.ttl_seconds, response, scope)
