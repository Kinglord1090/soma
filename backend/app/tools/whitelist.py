"""propose_whitelist_change: pauses the run to ask the user to approve a whitelist edit."""
from app.runtime.control import PendingInputRequired


def propose_whitelist_change(action: str, pattern: str, note: str | None = None, new_pattern: str | None = None, name: str | None = None) -> None:
    raise PendingInputRequired(
        kind="whitelist_change",
        payload={"action": action, "pattern": pattern, "note": note, "new_pattern": new_pattern, "name": name},
    )
