"""Register, login and current-user endpoints."""
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth as auth_lib
from app.auth import create_token, hash_password, verify_password, verify_token
from app.database import get_db
from app.models import User
from app.schemas import LoginIn, RegisterIn

router = APIRouter(prefix="/api/auth", tags=["auth"])


async def get_current_user(authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)) -> User:
    if not authorization:
        raise HTTPException(401, "not authenticated")
    token = authorization.removeprefix("Bearer ").strip()
    user_id = verify_token(token)
    if not user_id:
        raise HTTPException(401, "invalid or expired token")
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(401, "user not found")
    return user


def _auth_response(user: User) -> dict:
    return {"access_token": create_token(user.id), "user_id": user.id, "username": user.username, "is_admin": user.is_admin}


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _raise_if_limited(retry_after: int) -> None:
    if retry_after:
        raise HTTPException(429, "too many attempts, try again later", headers={"Retry-After": str(retry_after)})


@router.post("/register")
async def register(body: RegisterIn, request: Request, db: AsyncSession = Depends(get_db)):
    ip = _client_ip(request)
    _raise_if_limited(auth_lib.registrations_per_ip.retry_after(ip))
    auth_lib.registrations_per_ip.record(ip)
    existing = await db.execute(select(User).where(User.username == body.username))
    if existing.scalars().first():
        raise HTTPException(400, "username already taken")
    pw_hash, salt = hash_password(body.password)
    is_first_user = (await db.execute(select(func.count()).select_from(User))).scalar() == 0
    user = User(username=body.username, password_hash=pw_hash, password_salt=salt, is_admin=is_first_user)
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:  # lost a race with a concurrent registration of the same name
        await db.rollback()
        raise HTTPException(400, "username already taken")
    return _auth_response(user)


@router.post("/login")
async def login(body: LoginIn, request: Request, db: AsyncSession = Depends(get_db)):
    ip = _client_ip(request)
    user_key = f"{ip}|{body.username.lower()}"
    _raise_if_limited(max(auth_lib.login_failures_per_user.retry_after(user_key), auth_lib.login_failures_per_ip.retry_after(ip)))
    result = await db.execute(select(User).where(User.username == body.username))
    user = result.scalars().first()
    if user:
        ok = verify_password(body.password, user.password_hash, user.password_salt)
    else:
        auth_lib.dummy_verify(body.password)  # same work as a real check — no username-existence timing leak
        ok = False
    if not ok:
        auth_lib.login_failures_per_user.record(user_key)
        auth_lib.login_failures_per_ip.record(ip)
        raise HTTPException(401, "invalid credentials")
    auth_lib.login_failures_per_user.reset(user_key)
    return _auth_response(user)


@router.get("/me")
async def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "username": user.username, "is_admin": user.is_admin}
