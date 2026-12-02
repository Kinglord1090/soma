"""The in-memory dependency graph of one plan's tasks."""
from dataclasses import dataclass


@dataclass
class GraphTask:
    id: int
    description: str
    depends_on: list[int]
    execution: str
    success_criteria: str
    expected_output: str = ""
    status: str = "pending"
    result: str | None = None
    retry_count: int = 0
    split_from: int | None = None


class CycleError(ValueError):
    pass


class TaskGraph:
    def __init__(self, tasks: list[dict]) -> None:
        self.tasks: dict[int, GraphTask] = {
            t["id"]: GraphTask(
                id=t["id"],
                description=t["description"],
                depends_on=t.get("depends_on", []),
                execution=t.get("execution", "blocking"),
                success_criteria=t.get("success_criteria", ""),
                expected_output=t.get("expected_output", ""),
            )
            for t in tasks
        }
        self._validate_no_cycles()

    def _validate_no_cycles(self) -> None:
        visiting: set[int] = set()
        visited: set[int] = set()

        def visit(node_id: int) -> None:
            if node_id in visited:
                return
            if node_id in visiting:
                raise CycleError(f"cycle detected at task {node_id}")
            visiting.add(node_id)
            for dep in self.tasks.get(node_id, GraphTask(node_id, "", [], "blocking", "")).depends_on:
                if dep in self.tasks:
                    visit(dep)
            visiting.discard(node_id)
            visited.add(node_id)

        for tid in self.tasks:
            visit(tid)

    def ready_tasks(self) -> list[GraphTask]:
        out = []
        for t in self.tasks.values():
            if t.status != "pending":
                continue
            deps = [self.tasks[d] for d in t.depends_on if d in self.tasks]
            if all(d.status == "completed" for d in deps):
                out.append(t)
            elif any(d.status in ("failed", "skipped") for d in deps):
                t.status = "skipped"
        return out

    def all_resolved(self) -> bool:
        return all(t.status in ("completed", "failed", "skipped") for t in self.tasks.values())

    def next_id(self) -> int:
        return max(self.tasks.keys(), default=0) + 1

    def split_task(self, task_id: int, subtasks: list[dict]) -> list[int]:
        original = self.tasks[task_id]
        new_ids: list[int] = []
        prev_id: int | None = None
        for i, st in enumerate(subtasks):
            new_id = self.next_id() if i > 0 or True else task_id
            new_id = self.next_id()
            gt = GraphTask(
                id=new_id,
                description=st["description"],
                depends_on=[prev_id] if prev_id is not None else original.depends_on,
                execution="blocking",
                success_criteria=st.get("success_criteria", ""),
                expected_output=st.get("expected_output", ""),
                split_from=task_id,
            )
            self.tasks[new_id] = gt
            new_ids.append(new_id)
            prev_id = new_id

        for t in self.tasks.values():
            if t.id in new_ids:
                continue
            if task_id in t.depends_on:
                t.depends_on = [d for d in t.depends_on if d != task_id] + [new_ids[-1]]

        original.status = "skipped"
        return new_ids
