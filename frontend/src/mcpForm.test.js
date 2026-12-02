import { describe, expect, it } from "vitest";
import { allowListAfterToggle, emptyForm, formFromServer, parseEnv, serverPayload, splitLines } from "./mcpForm.js";

describe("mcp form helpers", () => {
  it("splits one item per line and ignores blanks", () => {
    expect(splitLines(" -y \n\n  @scope/server \n")).toEqual(["-y", "@scope/server"]);
  });

  it("parses KEY=value lines, keeping '=' inside values and allowing blank values", () => {
    expect(parseEnv("TOKEN=abc=def\nEMPTY=\nnot a pair\n =nokey")).toEqual({ TOKEN: "abc=def", EMPTY: "" });
  });

  it("builds the API payload", () => {
    const form = { ...emptyForm(), name: " notes ", command: " node ", args: "server.js\n--port=1", env: "A=1", timeout: "30" };
    expect(serverPayload(form)).toEqual({ name: "notes", command: "node", args: ["server.js", "--port=1"], env: { A: "1" }, timeout: 30 });
    expect(serverPayload({ ...form, timeout: "" }).timeout).toBe(120);
  });

  it("shows stored secrets as blank values, so saving again keeps them", () => {
    const form = formFromServer({ name: "n", command: "node", args: ["a", "b"], env_keys: ["TOKEN"], timeout: 45 });
    expect(form).toMatchObject({ args: "a\nb", env: "TOKEN=", timeout: "45" });
    expect(serverPayload(form).env).toEqual({ TOKEN: "" });
  });

  it("turns tool checkboxes into an allow-list, or null when everything is on", () => {
    const tools = [{ name: "a", exposed: true }, { name: "b", exposed: true }, { name: "c", exposed: true }];
    expect(allowListAfterToggle(tools, "b")).toEqual(["a", "c"]);
    const narrowed = [{ name: "a", exposed: true }, { name: "b", exposed: false }, { name: "c", exposed: true }];
    expect(allowListAfterToggle(narrowed, "b")).toBeNull();
    expect(allowListAfterToggle(narrowed, "a")).toEqual(["c"]);
  });
});
