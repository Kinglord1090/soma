// Turns what the MCP form holds (plain text boxes) into the JSON the API expects, and back.

export const splitLines = text => text.split("\n").map(line => line.trim()).filter(Boolean);

// "KEY=value" per line. A line with no "=" is ignored; a blank value is allowed and means
// "keep the value already stored" when editing a saved server.
export function parseEnv(text) {
  const env = {};
  for (const line of splitLines(text)) {
    const at = line.indexOf("=");
    if (at > 0) env[line.slice(0, at).trim()] = line.slice(at + 1);
  }
  return env;
}

export function serverPayload(form) {
  return {
    name: form.name.trim(),
    command: form.command.trim(),
    args: splitLines(form.args),
    env: parseEnv(form.env),
    timeout: Number(form.timeout) || 120,
  };
}

export const formFromServer = server => ({
  name: server.name,
  command: server.command,
  args: server.args.join("\n"),
  env: server.env_keys.map(key => `${key}=`).join("\n"),
  timeout: String(server.timeout),
});

export const emptyForm = () => ({ name: "", command: "", args: "", env: "", timeout: "120" });

// The allow-list to send after a checkbox change: `null` (everything) when every tool is on.
export function allowListAfterToggle(tools, toolName) {
  const exposed = new Set(tools.filter(t => t.exposed).map(t => t.name));
  if (exposed.has(toolName)) exposed.delete(toolName);
  else exposed.add(toolName);
  return exposed.size === tools.length ? null : [...exposed];
}
