import { ACTIVE_STATUSES } from "./runEvents.js";

const hasAnyTasks = run => run.planVersions.some(v => v.tasks.length > 0);
const hasAnswer = run => Boolean(run.finalAnswer || run.streamingAnswer);

// A finished run that never made a plan (a plain conversational reply) has no task panel to show.
export const isSettledDirectReply = run => !ACTIVE_STATUSES.includes(run.status) && !hasAnyTasks(run) && hasAnswer(run);

// Merges what the server says happened with what this page has sent but the server hasn't returned yet.
// Optimistic messages (id "tmp-...") are dropped once the server has the matching "<runId>-user" message.
export function mergeMessages(serverMessages, current, runs) {
  const knownIds = new Set(serverMessages.map(m => m.id));
  const runIdByClientId = new Map(runs.filter(r => r.clientId && r.runId).map(r => [r.clientId, r.runId]));
  const pending = current.filter(m => {
    if (!m.clientId) return false;
    const runId = runIdByClientId.get(m.clientId);
    return !(runId && knownIds.has(`${runId}-user`));
  });
  return [...serverMessages, ...pending];
}

// Orders the chat: each user message, then the run that answers it, then its answer if the server
// hasn't turned that into an assistant message yet. Runs with no message on this page go last.
export function buildTimeline(messages, runs) {
  const items = [];
  const shown = new Set();
  const runFor = message => message.clientId
    ? runs.find(r => r.clientId === message.clientId)
    : runs.find(r => r.runId && message.id === `${r.runId}-user`);

  const pushRun = (run, key) => {
    shown.add(run);
    const serverHasAnswer = run.runId && messages.some(m => m.id === `${run.runId}-assistant`);
    if (!isSettledDirectReply(run)) items.push({ kind: "run", key: `run-${key}`, run });
    if (!serverHasAnswer && hasAnswer(run)) items.push({ kind: "answer", key: `answer-${key}`, run });
  };

  for (const message of messages) {
    items.push({ kind: "message", key: message.id, message });
    if (message.role !== "user") continue;
    const run = runFor(message);
    if (run) pushRun(run, run.clientId || run.runId);
  }
  for (const run of runs) {
    if (!shown.has(run)) pushRun(run, run.clientId || run.runId);
  }
  return items;
}
