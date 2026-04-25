from __future__ import annotations

import asyncio
from functools import wraps
from typing import Any, Awaitable, Callable, Tuple, Type


def async_retry(
    *,
    attempts: int = 3,
    base_delay: float = 0.5,
    exceptions: Tuple[Type[BaseException], ...] = (Exception,),
) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
    def decorator(fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        @wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            last: BaseException | None = None
            for i in range(attempts):
                try:
                    return await fn(*args, **kwargs)
                except exceptions as e:
                    last = e
                    if i < attempts - 1:
                        await asyncio.sleep(base_delay * (2**i))
            assert last is not None
            raise last

        return wrapper

    return decorator
