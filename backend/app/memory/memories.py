"""Reads the user's standing memories from markdown files."""
from app.memory.library import MdLibrary


def load_all_memories(directory: str, exclude: frozenset[str] = frozenset()) -> str:
    lib = MdLibrary(directory)
    blocks = []
    for fn in lib.list_files():
        if fn in exclude:
            continue
        doc = lib.load(fn)
        blocks.append(f"### {doc.title}\n{doc.body}")
    return "\n\n".join(blocks)

