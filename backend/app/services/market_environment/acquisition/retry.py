from datetime import timedelta
import random

def retry_delay(attempt: int, retry_after_seconds: float | None = None, *, cap_seconds: float = 60.0) -> float:
    if retry_after_seconds is not None: return min(max(retry_after_seconds,0.0),cap_seconds)
    base=min((2 ** max(attempt,0))*0.5,cap_seconds)
    return min(cap_seconds,base*(0.75+random.random()*0.5))
