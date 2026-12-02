"""Reads the user's standing memories from markdown files."""
from app.memory.library import MdLibrary


def load_all_memories(directory: str) -> str:
    lib = MdLibrary(directory)
    blocks = []
    for fn in lib.list_files():
        doc = lib.load(fn)
        blocks.append(f"### {doc.title}\n{doc.body}")
    return "\n\n".join(blocks)

