from fastapi import Depends, HTTPException, Header
from .security import decode_token
from .db import q

async def user_from_token(t: str):
    try: d = decode_token(t)
    except Exception: raise HTTPException(401, "Invalid or expired token")
    r = await q("SELECT id,email,username,role,is_active,plan_id FROM users WHERE id=:i", i=int(d["sub"]))
    if not r or not r[0]["is_active"]: raise HTTPException(401, "Account inactive")
    return r[0]

async def current_user(authorization: str = Header("")):
    return await user_from_token(authorization.removeprefix("Bearer "))

async def admin_user(u=Depends(current_user)):
    if u["role"] != "admin": raise HTTPException(403, "Admin only")
    return u
