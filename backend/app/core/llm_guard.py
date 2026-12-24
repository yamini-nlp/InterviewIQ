from fastapi import Depends

from app.auth.dependencies import get_current_user
from app.config import settings
from app.core.rate_limiter import check_rate_limit

DAY_SECONDS = 60 * 60 * 24


def llm_limit(bucket: str, per_minute: int):
    async def dependency(current_user: dict = Depends(get_current_user)) -> dict:
        user_id = current_user["id"]
        await check_rate_limit(f"llm:{bucket}:{user_id}", limit=per_minute, window_seconds=60)
        await check_rate_limit(
            f"llm_day:{user_id}", limit=settings.llm_daily_quota, window_seconds=DAY_SECONDS
        )
        return current_user

    return dependency
