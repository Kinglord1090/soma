import { useEffect, useState } from "react";
import { api } from "../api/client.js";
const inputCls = "w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary";
export default function SkillsPage() {
  const [skills, setSkills] = useState([]);
  const [draftPrompt, setDraftPrompt] = useState("");
  const [openId, setOpenId] = useState(null);
  const [editTitle, setEditTitle] = useState("");
  const [editTags, setEditTags] = useState("");
  const [editBody, setEditBody] = useState("");
  const [loadingContent, setLoadingContent] = useState(false);
  const [improving, setImproving] = useState(false);
  const [saved, setSaved] = useState(false);
  const load = () => api.skills.list().then(setSkills);
  useEffect(() => {
    load();
  }, []);
  const requestDraft = async e => {
    e.preventDefault();
    if (!draftPrompt.trim()) return;
    await api.skills.draft(draftPrompt);
    setDraftPrompt("");
    load();
  };
  const approve = async (id, e) => {
    e.stopPropagation();
    await api.skills.approve(id);
    load();
  };
  const remove = async (id, e) => {
    e.stopPropagation();
    if (!window.confirm("Delete this skill?")) return;
    await api.skills.remove(id);
    if (openId === id) setOpenId(null);
    load();
  };
  const openSkill = async s => {
    if (openId === s.id) {
      setOpenId(null);
      return;
    }
    setOpenId(s.id);
    setLoadingContent(true);
    const content = await api.skills.content(s.id);
    setEditTitle(content.title);
    setEditTags((content.tags || []).join(", "));
    setEditBody(content.body);
    setLoadingContent(false);
  };
  const save = async id => {
    await api.skills.update(id, {
      title: editTitle,
      tags: editTags.split(",").map(t => t.trim()).filter(Boolean),
      body: editBody
    });
    setSaved(true);
    setTimeout(() => setSaved(false), 1500);
    load();
  };
  const improveWithAI = async id => {
    setImproving(true);
    try {
      const improved = await api.skills.improve(id);
      setEditTitle(improved.title);
      setEditTags((improved.tags || []).join(", "));
      setEditBody(improved.body);
    } finally {
      setImproving(false);
    }
  };
  return <div className="h-full overflow-y-auto p-6">
      <h1 className="text-lg text-secondary-bright mb-1">skills</h1>
      <p className="text-text-faint text-xs mb-5">
        modular procedures the Executor can use, composed strictly from the fixed tool set — never a new tool
        itself. new ones can be captured automatically from successful runs, or drafted below from a description.
        click any skill to edit it directly, or have AI suggest an improved version to review first.
      </p>

      <form onSubmit={requestDraft} className="max-w-4xl border border-line rounded-lg bg-bg-panel p-4 mb-6 space-y-3">
        <div className="text-xs text-text-faint mb-1">describe steps or tools to follow — a draft skill will be created for you to review</div>
        <textarea aria-label="skill description" value={draftPrompt} onChange={e => setDraftPrompt(e.target.value)} rows={3} placeholder="e.g. when checking a site's uptime, browser_open the URL then browser_read to confirm it loaded..." className={inputCls} />
        <button type="submit" disabled={!draftPrompt.trim()} className="px-4 py-2 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-sm hover:bg-secondary-dim/60 disabled:opacity-40 transition-colors">
          draft skill
        </button>
      </form>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 max-w-6xl items-start">
        {skills.map(s => <div key={s.id || s.name} className={`border rounded-lg p-4 min-w-0 ${s.approved === false ? "border-ink-orange/60 bg-ink-orange/5" : "border-line bg-bg-panel"}`}>
            <button type="button" aria-expanded={openId === s.id} className="w-full flex items-center gap-2 mb-1 text-left" onClick={() => openSkill(s)}>
              <span className="text-secondary-bright text-sm flex-1 min-w-0 truncate">{s.name}</span>
              {s.approved === false && <span className="text-[10px] px-1.5 py-0.5 rounded border border-ink-orange/60 text-ink-orange shrink-0">awaiting approval</span>}
              <span aria-hidden="true" className="text-text-faint text-xs shrink-0">{openId === s.id ? "▾" : "▸"}</span>
            </button>
            {s.tags?.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5">
                {s.tags.map(t => <span key={t} className="text-[10px] px-1.5 py-0.5 rounded border border-line text-text-faint">{t}</span>)}
              </div>}
            <div className="mt-2.5 flex gap-3">
              {s.approved === false && <button onClick={e => approve(s.id, e)} className="text-xs text-secondary-bright hover:underline">approve</button>}
              <button onClick={e => remove(s.id, e)} className="text-xs text-text-faint hover:text-ink-red">delete</button>
            </div>

            {openId === s.id && <div className="mt-3 pt-3 border-t border-line space-y-2.5" onClick={e => e.stopPropagation()}>
                {loadingContent ? <div className="text-text-faint text-xs">loading...</div> : <>
                    <input className={inputCls} value={editTitle} onChange={e => setEditTitle(e.target.value)} aria-label="skill title" placeholder="title" />
                    <input className={inputCls} value={editTags} onChange={e => setEditTags(e.target.value)} aria-label="skill tags" placeholder="tags, comma separated" />
                    <textarea className={`${inputCls} font-mono text-xs`} aria-label="skill body" rows={8} value={editBody} onChange={e => setEditBody(e.target.value)} />
                    <div className="flex gap-2">
                      <button onClick={() => save(s.id)} className="px-3 py-1.5 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-xs hover:bg-secondary-dim/60 transition-colors">
                        {saved ? "saved ✓" : "save"}
                      </button>
                      <button onClick={() => improveWithAI(s.id)} disabled={improving} className="px-3 py-1.5 rounded-md border border-line text-text-muted text-xs hover:text-text hover:border-secondary-dim disabled:opacity-40 transition-colors">
                        {improving ? "improving..." : "improve with AI"}
                      </button>
                    </div>
                    <div className="text-[10px] text-text-faint">
                      "improve with AI" only fills in a suggestion above — nothing is saved until you hit save.
                    </div>
                  </>}
              </div>}
          </div>)}
      </div>
    </div>;
}
