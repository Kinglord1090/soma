"""Browse and edit retrospect files."""
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.memory.library import MdLibrary
from app.models import User
from app.routers.auth import get_current_user

router = APIRouter(prefix="/api/retrospects", tags=["retrospects"])
settings = get_settings()


class RetrospectUpdateIn(BaseModel):
    reusable_lesson: str
    tags: list[str] = []


def _lib() -> MdLibrary:
    return MdLibrary(settings.retrospects_dir)


def _file_number(doc) -> int:
    try:
        return int(doc.extra.get("file_number", 0))
    except (ValueError, TypeError):
        return 0


def _success_score(doc) -> float:
    try:
        return float(doc.extra.get("success_score", 0.0))
    except (ValueError, TypeError):
        return 0.0


def _find_by_number(lib: MdLibrary, file_number: int):
    for fn in lib.list_files():
        doc = lib.load(fn)
        if _file_number(doc) == file_number:
            return fn, doc
    return None, None


@router.get("/tags")
async def list_tags(user: User = Depends(get_current_user)):
    lib = _lib()
    counts = Counter()
    for fn in lib.list_files():
        for tag in lib.load(fn).tags:
            counts[tag] += 1
    return [{"tag": tag, "count": count} for tag, count in counts.most_common()]


@router.get("")
async def list_retrospects(limit: int = 30, offset: int = 0, user: User = Depends(get_current_user)):
    lib = _lib()
    docs = [(fn, lib.load(fn)) for fn in lib.list_files()]
    docs.sort(key=lambda pair: _file_number(pair[1]), reverse=True)
    page = docs[offset:offset + limit]
    return [
        {
            "id": fn,
            "file_number": _file_number(doc),
            "success_score": _success_score(doc),
            "reusable_lesson": doc.body,
            "tags": doc.tags,
            "created_at": doc.created_at,
        }
        for fn, doc in page
    ]


@router.get("/{file_number}/content")
async def get_content(file_number: int, user: User = Depends(get_current_user)):
    lib = _lib()
    fn, doc = _find_by_number(lib, file_number)
    if doc is None:
        raise HTTPException(404, "retrospect not found")
    return {"content": doc.body}


@router.patch("/{file_number}")
async def update_retrospect(file_number: int, body: RetrospectUpdateIn, user: User = Depends(get_current_user)):
    lib = _lib()
    fn, doc = _find_by_number(lib, file_number)
    if doc is None:
        raise HTTPException(404, "retrospect not found")
    lib.save(
        fn, doc.title, body.tags, body.reusable_lesson,
        extra={"file_number": file_number, "success_score": _success_score(doc)},
        created_at=doc.created_at,
    )
    return {"ok": True}


@router.delete("/{file_number}")
async def delete_retrospect(file_number: int, user: User = Depends(get_current_user)):
    lib = _lib()
    fn, doc = _find_by_number(lib, file_number)
    if doc is None:
        raise HTTPException(404, "retrospect not found")
    lib.delete(fn)
    return {"ok": True}
