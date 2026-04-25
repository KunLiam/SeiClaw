from __future__ import annotations

import hashlib
import json
import time
from functools import wraps
from typing import Any, Awaitable, Callable, Dict, Tuple


def _stable_key(func_name: str, args: Tuple[Any, ...], kwargs: Dict[str, Any]) -> str:
    try:
        payload = json.dumps({"a": args, "k": kwargs}, sort_keys=True, default=str)
    except TypeError:
        payload = f"{func_name!s}{args!r}{kwargs!r}"
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()


def smart_cache(ttl: int = 3600) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
    cache: Dict[str, Dict[str, Any]] = {}

    def decorator(func: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            key = _stable_key(func.__name__, args, kwargs)
            now = time.time()
            hit = cache.get(key)
            if hit and now - float(hit["timestamp"]) < ttl:
                return hit["result"]
            result = await func(*args, **kwargs)
            cache[key] = {"result": result, "timestamp": now}
            return result

        return wrapper

    return decorator
