"""Conversation state storage for the advisor."""

from redis.asyncio import Redis


class SessionStore:
    def __init__(self, redis_url: str | None = None) -> None:
        self.memory: dict[str, str] = {}
        self.redis = Redis.from_url(redis_url, decode_responses=True) if redis_url else None

    async def get(self, key: str) -> str | None:
        if self.redis is not None:
            value = await self.redis.get("skyline:session:" + key)
            return str(value) if value is not None else None
        return self.memory.get(key)

    async def put(self, key: str, value: str) -> None:
        if self.redis is not None:
            await self.redis.set("skyline:session:" + key, value, ex=7200)
        else:
            self.memory[key] = value

    async def delete(self, key: str) -> None:
        if self.redis is not None:
            await self.redis.delete("skyline:session:" + key)
        else:
            self.memory.pop(key, None)
