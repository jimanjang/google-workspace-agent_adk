import json
import redis


class Session:
    def __init__(self, redis_url: str, ttl: int = 3600):
        self.redis = redis.from_url(redis_url, decode_responses=True)
        self.ttl = ttl

    def init(self, sid: str, data: dict, graph: list[dict]):
        self.redis.set(
            f"session:{sid}",
            json.dumps({"data": data, "graph": graph}),
            ex=self.ttl,
        )

    def get(self, sid: str) -> dict:
        raw = self.redis.get(f"session:{sid}")
        return json.loads(raw) if raw else None

    def save(self, sid: str, state: dict):
        self.redis.set(
            f"session:{sid}",
            json.dumps(state),
            ex=self.ttl,
        )
