from fastapi import Depends, HTTPException
from app.api.deps import get_current_user

def require_market_environment_platform_admin(user=Depends(get_current_user)):
    role = str(getattr(user, "role", "")).strip().lower()
    if role not in {"admin", "platform_admin", "superadmin"}:
        raise HTTPException(status_code=403, detail="Platform administrator access is required to change global Market Environment connector settings.")
    return user
