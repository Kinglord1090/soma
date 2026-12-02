import { describe, expect, it } from "vitest";
import { newRun } from "./runEvents.js";
import { buildTimeline, mergeMessages } from "./timeline.js";

const user = (id, extra = {}) => ({ id, role: "user", content: id, ...extra });
const assistant = id => ({ id, role: "assistant", content: id });
const run = (fields = {}) => ({ ...newRun(fields.clientId ?? null), ...fields });
const kinds = items => items.map(i => i.kind);

describe("buildTimeline", () => {
  it("puts each run right after the message that started it, in message order", () => {
    const runs = [run({ runId: "r1", status: "done", planVersions: [{ tasks: [{ id: 1 }] }] }), run({ runId: "r2", status: "running" })];
    const messages = [user("r1-user"), assistant("r1-assistant"), user("r2-user")];
    const items = buildTimeline(messages, runs);
    expect(kinds(items)).toEqual(["message", "run", "message", "message", "run"]);
    expect(items[1].run.runId).toBe("r1");
    expect(items[4].run.runId).toBe("r2");
  });

  it("matches runs to messages by id, not position, so parallel runs stay with their own prompt", () => {
    const runs = [run({ runId: "r2", status: "running" }), run({ runId: "r1", status: "running" })];
    const items = buildTimeline([user("r1-user"), user("r2-user")], runs);
    expect(items.filter(i => i.kind === "run").map(i => i.run.runId)).toEqual(["r1", "r2"]);
  });

  it("shows an optimistic message with its run before the server has heard of either", () => {
    const items = buildTimeline([user("tmp-1", { clientId: "c1" })], [run({ clientId: "c1" })]);
    expect(kinds(items)).toEqual(["message", "run"]);
  });

  it("shows a streaming answer bubble until the server has an assistant message for it", () => {
    const streaming = run({ runId: "r1", status: "running", streamingAnswer: "par" });
    expect(kinds(buildTimeline([user("r1-user")], [streaming]))).toEqual(["message", "run", "answer"]);
    expect(kinds(buildTimeline([user("r1-user"), assistant("r1-assistant")], [streaming]))).toEqual(["message", "run", "message"]);
  });

  it("skips the task panel for a plain conversational reply", () => {
    const reply = run({ runId: "r1", status: "done", finalAnswer: "hello!" });
    expect(kinds(buildTimeline([user("r1-user")], [reply]))).toEqual(["message", "answer"]);
  });

  it("still shows runs this page has no message for (started elsewhere)", () => {
    expect(kinds(buildTimeline([], [run({ runId: "r1", status: "running" })]))).toEqual(["run"]);
  });
});

describe("mergeMessages", () => {
  it("keeps a message that hasn't reached the server yet, and drops it once the server has it", () => {
    const pending = user("tmp-1", { clientId: "c1" });
    const other = user("tmp-2", { clientId: "c2" });
    const runs = [run({ clientId: "c1", runId: "r1" }), run({ clientId: "c2" })];
    const merged = mergeMessages([user("r0-user")], [pending, other], runs);
    expect(merged.map(m => m.id)).toEqual(["r0-user", "tmp-1", "tmp-2"]);
    const later = mergeMessages([user("r0-user"), user("r1-user")], merged, runs);
    expect(later.map(m => m.id)).toEqual(["r0-user", "r1-user", "tmp-2"]);
  });
});
