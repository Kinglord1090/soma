import { useEffect, useState } from "react";
import { api } from "../api/client.js";
import { useTheme } from "../ThemeContext.jsx";
function Field({
  label,
  children,
  hint
}) {
  return <label className="block mb-4">
      <div className="text-xs text-text-faint mb-1.5">{label}</div>
      {children}
      {hint && <div className="text-[10px] text-text-faint mt-1">{hint}</div>}
    </label>;
}
function Checkbox({
  label,
  checked,
  onChange,
  hint
}) {
  return <label className="flex items-start gap-2.5 mb-4 cursor-pointer">
      <input type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)} className="mt-0.5 accent-secondary" />
      <div>
        <div className="text-sm text-text">{label}</div>
        {hint && <div className="text-[10px] text-text-faint mt-0.5">{hint}</div>}
      </div>
    </label>;
}
const NUMERIC = ["temperature", "max_tokens", "timeout", "retries", "input_cost_per_1m", "output_cost_per_1m", "usd_to_inr_rate", "json_repair_attempts", "executor_max_retries", "retrospect_top_k", "task_repair_attempts", "max_replans_per_run"];
const inputCls = "w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text focus:outline-none focus:border-secondary";
export default function SettingsPage() {
  const {
    theme,
    toggleTheme
  } = useTheme();
  const [settings, setSettings] = useState(null);
  const [apiKey, setApiKey] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    api.settings.get().then(setSettings);
  }, []);
  if (!settings) return <div className="p-6 text-text-faint text-sm">loading...</div>;
  const update = (field, value) => setSettings(s => ({
    ...s,
    [field]: value
  }));
  const pkey = key => `${settings.provider === "azure" ? "azure" : "local"}_${key}`;
  const av = key => settings[pkey(key)];
  const pupdate = (key, value) => update(pkey(key), value);
  const selectProvider = provider => {
    update("provider", provider);
  };
  const save = async () => {
    const payload = {
      provider: settings.provider,
      local_model: settings.local_model,
      local_base_url: settings.local_base_url,
      azure_model: settings.azure_model,
      azure_base_url: settings.azure_base_url,
      azure_deployment: settings.azure_deployment
    };
    for (const key of ["supports_temperature", "use_max_completion_tokens", "temperature", "max_tokens", "timeout", "retries", "json_mode", "json_strict_schema", "planner_model", "validator_model", "executor_model", "input_cost_per_1m", "output_cost_per_1m", "json_repair_attempts", "executor_max_retries", "retrospect_top_k", "task_repair_attempts", "max_replans_per_run", "convert_cost_to_inr", "usd_to_inr_rate"]) {
      payload[`local_${key}`] = settings[`local_${key}`];
      payload[`azure_${key}`] = settings[`azure_${key}`];
    }
    // Number fields hold the typed text so they can be cleared; a cleared one keeps its saved value.
    for (const key of Object.keys(payload)) {
      const short = key.replace(/^(local|azure)_/, "");
      if (!NUMERIC.includes(short)) continue;
      if (String(payload[key] ?? "").trim() === "") delete payload[key];
      else payload[key] = Number(payload[key]);
    }
    if (apiKey) payload.api_key = apiKey;
    await api.settings.update(payload);
    setSaved(true);
    setTimeout(() => setSaved(false), 1500);
  };
  const isAzure = settings.provider === "azure";
  return <div className="h-full overflow-y-auto p-6">
      <h1 className="text-lg text-secondary-bright mb-1">settings</h1>
      <p className="text-text-faint text-xs mb-5">every important parameter is configurable, live</p>

      <div className="max-w-3xl">
        <div className="border border-line rounded-lg bg-bg-panel p-5 mb-4">
          <div className="text-sm text-text mb-3">appearance</div>
          <label className="flex items-center justify-between cursor-pointer">
            <div>
              <div className="text-sm text-text">dark theme</div>
              <div className="text-[10px] text-text-faint mt-0.5">
                {theme === "dark" ? "on — matches your system by default" : "off — light theme"}
              </div>
            </div>
            <button type="button" onClick={toggleTheme} role="switch" aria-checked={theme === "dark"} className={`relative w-11 h-6 rounded-full transition-colors shrink-0 ${theme === "dark" ? "bg-secondary" : "bg-line"}`}>
              <span className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-bg shadow transition-transform ${theme === "dark" ? "translate-x-5" : "translate-x-0"}`} />
            </button>
          </label>
        </div>

        <div className="border border-line rounded-lg bg-bg-panel p-5 mb-4">
          <div className="text-sm text-text mb-3">LLM provider</div>

          <Field label="PROVIDER">
            <div className="flex gap-2">
              <button type="button" onClick={() => selectProvider("local")} className={`flex-1 py-2 rounded-md border text-sm ${!isAzure ? "border-secondary-dim bg-secondary-dim/20 text-secondary-bright" : "border-line text-text-muted hover:text-text"}`}>
                local / OpenAI-compatible
              </button>
              <button type="button" onClick={() => selectProvider("azure")} className={`flex-1 py-2 rounded-md border text-sm ${isAzure ? "border-secondary-dim bg-secondary-dim/20 text-secondary-bright" : "border-line text-text-muted hover:text-text"}`}>
                Azure OpenAI
              </button>
            </div>
          </Field>

          {isAzure ? <>
              <Field label="MODEL" hint="sent for reference only — the deployment below determines the actual model">
                <input className={inputCls} value={settings.azure_model} onChange={e => update("azure_model", e.target.value)} />
              </Field>
              <Field label="BASE_URL (e.g. https://<resource>.openai.azure.com)">
                <input className={inputCls} value={settings.azure_base_url} onChange={e => update("azure_base_url", e.target.value)} />
              </Field>
              <Field label="AZURE_DEPLOYMENT">
                <input className={inputCls} value={settings.azure_deployment} onChange={e => update("azure_deployment", e.target.value)} />
              </Field>
            </> : <>
              <Field label="MODEL">
                <input className={inputCls} value={settings.local_model} onChange={e => update("local_model", e.target.value)} />
              </Field>
              <Field label="BASE_URL (any OpenAI-compatible endpoint)">
                <input className={inputCls} value={settings.local_base_url} onChange={e => update("local_base_url", e.target.value)} />
              </Field>
            </>}

          <Field label="API_KEY (leave blank to keep current)">
            <input className={inputCls} type="password" value={apiKey} onChange={e => setApiKey(e.target.value)} />
          </Field>

          <Checkbox label="SUPPORTS_TEMPERATURE" checked={av("supports_temperature")} onChange={v => pupdate("supports_temperature", v)} hint="Turn off if the deployment rejects a custom temperature (common on reasoning models)." />
          <Checkbox label="USE_MAX_COMPLETION_TOKENS" checked={av("use_max_completion_tokens")} onChange={v => pupdate("use_max_completion_tokens", v)} hint='Send "max_completion_tokens" instead of "max_tokens" — required by newer OpenAI/Azure deployments.' />

          <div className="grid grid-cols-2 gap-3">
            <Field label="TEMPERATURE" hint={!av("supports_temperature") ? "ignored — SUPPORTS_TEMPERATURE is off" : "set as low as your deployment allows"}>
              <input className={inputCls} type="number" step="0.1" disabled={!av("supports_temperature")} value={av("temperature")} onChange={e => pupdate("temperature", e.target.value)} />
            </Field>
            <Field label="MAX_TOKENS">
              <input className={inputCls} type="number" value={av("max_tokens")} onChange={e => pupdate("max_tokens", e.target.value)} />
            </Field>
            <Field label="TIMEOUT (s)">
              <input className={inputCls} type="number" value={av("timeout")} onChange={e => pupdate("timeout", e.target.value)} />
            </Field>
            <Field label="RETRIES">
              <input className={inputCls} type="number" value={av("retries")} onChange={e => pupdate("retries", e.target.value)} />
            </Field>
          </div>
        </div>

        <div className="border border-line rounded-lg bg-bg-panel p-5 mb-4">
          <div className="text-sm text-text mb-3">model routing (blank = use MODEL above)</div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <Field label="PLANNER_MODEL">
              <input className={inputCls} value={av("planner_model")} onChange={e => pupdate("planner_model", e.target.value)} />
            </Field>
            <Field label="VALIDATOR_MODEL">
              <input className={inputCls} value={av("validator_model")} onChange={e => pupdate("validator_model", e.target.value)} />
            </Field>
            <Field label="EXECUTOR_MODEL">
              <input className={inputCls} value={av("executor_model")} onChange={e => pupdate("executor_model", e.target.value)} />
            </Field>
          </div>
        </div>

        <div className="border border-line rounded-lg bg-bg-panel p-5 mb-4">
          <div className="text-sm text-text mb-3">cost tracking (USD per 1M tokens)</div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="INPUT_COST_PER_1M">
              <input className={inputCls} type="number" step="0.01" value={av("input_cost_per_1m")} onChange={e => pupdate("input_cost_per_1m", e.target.value)} />
            </Field>
            <Field label="OUTPUT_COST_PER_1M">
              <input className={inputCls} type="number" step="0.01" value={av("output_cost_per_1m")} onChange={e => pupdate("output_cost_per_1m", e.target.value)} />
            </Field>
          </div>
          <Checkbox label="CONVERT_COST_TO_INR" checked={av("convert_cost_to_inr")} onChange={v => pupdate("convert_cost_to_inr", v)} hint="Show estimated cost in Metrics as ₹ (converted from the USD rates above) instead of $. On by default." />
          <Field label="USD_TO_INR_RATE" hint={!av("convert_cost_to_inr") ? "ignored — CONVERT_COST_TO_INR is off" : "manually set, not live-fetched — SOMA doesn't call an FX API for this"}>
            <input className={inputCls} type="number" step="0.01" disabled={!av("convert_cost_to_inr")} value={av("usd_to_inr_rate")} onChange={e => pupdate("usd_to_inr_rate", e.target.value)} />
          </Field>
        </div>

        <div className="border border-line rounded-lg bg-bg-panel p-5 mb-4">
          <div className="text-sm text-text mb-3">JSON compatibility</div>
          <Field label="JSON_MODE">
            <select className={inputCls} value={av("json_mode")} onChange={e => pupdate("json_mode", e.target.value)}>
              <option value="native">native</option>
              <option value="prompted">prompted</option>
              <option value="extraction">extraction</option>
              <option value="repair">repair</option>
            </select>
          </Field>
          <Field label="JSON_REPAIR_ATTEMPTS">
            <input className={inputCls} type="number" value={av("json_repair_attempts")} onChange={e => pupdate("json_repair_attempts", e.target.value)} />
          </Field>
          <Checkbox label="JSON_STRICT_SCHEMA" checked={av("json_strict_schema")} onChange={v => pupdate("json_strict_schema", v)} hint='Native mode defaults to the loose {"type":"json_object"} contract, which works everywhere including Azure. Only turn this on if your endpoint supports full strict json_schema enforcement.' />
        </div>

        <div className="border border-line rounded-lg bg-bg-panel p-5 mb-4">
          <div className="text-sm text-text mb-3">execution engine</div>
          <Field label="EXECUTOR_MAX_RETRIES">
            <input className={inputCls} type="number" value={av("executor_max_retries")} onChange={e => pupdate("executor_max_retries", e.target.value)} />
          </Field>
          <Field label="RETROSPECT_TOP_K">
            <input className={inputCls} type="number" value={av("retrospect_top_k")} onChange={e => pupdate("retrospect_top_k", e.target.value)} />
          </Field>
        </div>

        <div className="border border-line rounded-lg bg-bg-panel p-5 mb-4">
          <div className="text-sm text-text mb-3">repair ladder</div>
          <Field label="TASK_REPAIR_ATTEMPTS" hint="Once a task exhausts EXECUTOR_MAX_RETRIES, how many times the Repairer may retry-differently/split/give-up before failing it for real.">
            <input className={inputCls} type="number" value={av("task_repair_attempts")} onChange={e => pupdate("task_repair_attempts", e.target.value)} />
          </Field>
          <Field label="MAX_REPLANS_PER_RUN" hint="If a task's repair gives up, how many times the Planner may automatically revise the rest of the plan for one run.">
            <input className={inputCls} type="number" value={av("max_replans_per_run")} onChange={e => pupdate("max_replans_per_run", e.target.value)} />
          </Field>
        </div>

        <button onClick={save} className="px-4 py-2.5 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-sm hover:bg-secondary-dim/60 transition-colors">
          {saved ? "saved ✓" : "save settings"}
        </button>
      </div>
    </div>;
}
