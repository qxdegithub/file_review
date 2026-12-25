import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import type { KnowledgeItem, Me } from "../types";
import { EmptyState, ErrorBanner, formatTime, label, shortId, StatusBadge } from "../ui";

const kindMarks: Record<string, string> = {
  template: "T",
  policy: "P",
  handbook: "H",
  rule_source: "R"
};

export function KnowledgePage({
  me,
  onTrace
}: {
  me: Me;
  onTrace: (query: Record<string, string>) => void;
}) {
  const [items, setItems] = useState<KnowledgeItem[]>([]);
  const [kind, setKind] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"file" | "writing">("writing");
  const [title, setTitle] = useState("");
  const [itemKind, setItemKind] = useState("policy");
  const [category, setCategory] = useState("规范/通用");
  const [tags, setTags] = useState("");
  const [scope, setScope] = useState("private");
  const [content, setContent] = useState("");
  const [file, setFile] = useState<File | null>(null);

  async function load() {
    try {
      const query = kind ? `?kind=${encodeURIComponent(kind)}` : "";
      setItems((await api<{ items: KnowledgeItem[] }>(`/api/knowledge${query}`)).items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "加载知识资料失败");
    }
  }

  useEffect(() => {
    void load();
  }, [kind]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = new FormData();
    body.append("title", title);
    body.append("kind", itemKind);
    body.append("category", category);
    body.append("tags", tags);
    body.append("scope", scope);
    if (mode === "writing") body.append("content", content);
    if (mode === "file" && file) body.append("file", file);
    try {
      const created = await api<KnowledgeItem>("/api/knowledge", { method: "POST", body });
      setItems((current) => [created, ...current]);
      setShowCreate(false);
      setTitle("");
      setContent("");
      setFile(null);
      setNotice("草稿已创建。草稿不会进入审查检索，只有在列表中确认发布后才会被使用。");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "知识资料创建失败");
    } finally {
      setBusy(false);
    }
  }

  async function publish(item: KnowledgeItem) {
    setError("");
    setBusy(true);
    try {
      const updated = await api<KnowledgeItem>(`/api/knowledge/${item.id}/publish`, { method: "POST" });
      setItems((current) => current.map((entry) => (entry.id === item.id ? updated : entry)));
      setNotice(`「${item.title}」已发布到${label(item.scope)}范围。`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "发布失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div>
          <p className="eyebrow dark">GOVERNED KNOWLEDGE</p>
          <h1>知识库</h1>
          <p>模板、规范、审核手册和规则来源统一归类并版本化。草稿默认私有，发布范围决定谁能检索。</p>
        </div>
        <button className="button primary" onClick={() => setShowCreate((value) => !value)}>＋ 添加知识资料</button>
      </section>
      <ErrorBanner error={error} />
      {notice && <div className="notice-banner" role="status"><span>✓</span>{notice}</div>}

      <section className="knowledge-privacy-strip">
        <div><i>◇</i><strong>个人草稿私有</strong><span>仅创建者可读，不进入检索上下文</span></div>
        <div><i>⌂</i><strong>团队共享</strong><span>发布时明确授予本团队成员</span></div>
        <div><i>◎</i><strong>组织共享</strong><span>需管理员发布，历史版本固定引用</span></div>
      </section>

      {showCreate && (
        <section className="panel upload-panel">
          <div className="panel-heading">
            <div><span className="step-number">KB</span><div><h2>创建知识草稿</h2><p>上传文件或直接编写要求；发布前不会影响任何审查。</p></div></div>
            <button className="icon-button" onClick={() => setShowCreate(false)}>×</button>
          </div>
          <form onSubmit={submit}>
            <div className="segmented">
              <button type="button" className={mode === "writing" ? "active" : ""} onClick={() => setMode("writing")}>✎ 编写要求</button>
              <button type="button" className={mode === "file" ? "active" : ""} onClick={() => setMode("file")}>⇧ 上传文件</button>
            </div>
            <div className="form-grid knowledge-grid">
              <label className="field-label">标题<input value={title} onChange={(event) => setTitle(event.target.value)} required placeholder="例如：采购合同审核规范" /></label>
              <label className="field-label">资料类型<select value={itemKind} onChange={(event) => setItemKind(event.target.value)}><option value="template">文件模板</option><option value="policy">规范 / 政策</option><option value="handbook">审核手册</option><option value="rule_source">规则来源</option></select></label>
              <label className="field-label">分类路径<input value={category} onChange={(event) => setCategory(event.target.value)} placeholder="合同/采购" /></label>
              <label className="field-label">标签<input value={tags} onChange={(event) => setTags(event.target.value)} placeholder="采购, 交付, 付款" /></label>
              <label className="field-label">发布范围<select value={scope} onChange={(event) => setScope(event.target.value)}><option value="private">个人私有</option><option value="team">团队共享</option>{me.roles.includes("admin") && <option value="tenant">组织共享</option>}</select></label>
              {mode === "writing" ? (
                <label className="field-label wide-field">要求正文<textarea rows={6} value={content} onChange={(event) => setContent(event.target.value)} placeholder="逐条写明应遵守的要求、适用范围和例外条件…" required /></label>
              ) : (
                <label className="field-label file-drop wide-field"><span>知识文件</span><input type="file" onChange={(event) => setFile(event.target.files?.[0] ?? null)} required /><div><strong>{file ? file.name : "选择 PDF、Office、文本或图片"}</strong><span>原始文件、Markdown、结构条款和索引将使用同一个版本号保存</span></div></label>
              )}
            </div>
            <div className="form-actions"><span className="privacy-hint"><i>◇</i> 新建内容状态为草稿，发布是单独的显式操作。</span><button className="button primary" disabled={busy}>{busy ? "保存中…" : "保存为草稿 →"}</button></div>
          </form>
        </section>
      )}

      <section className="panel table-panel">
        <div className="panel-heading compact">
          <div><h2>可访问资料</h2><p>共 {items.length} 项 · 列表已经按当前用户的可见范围过滤</p></div>
          <div className="filter-pills">
            {[["", "全部"], ["template", "模板"], ["policy", "规范"], ["handbook", "手册"], ["rule_source", "规则来源"]].map(([value, text]) => (
              <button key={value} className={kind === value ? "active" : ""} onClick={() => setKind(value)}>{text}</button>
            ))}
          </div>
        </div>
        {items.length === 0 ? (
          <EmptyState title="没有匹配的知识资料" text="创建私有草稿，或切换其他资料类型查看。" />
        ) : (
          <div className="knowledge-grid-list">
            {items.map((item) => (
              <article className="knowledge-card" key={item.id}>
                <div className="knowledge-card-top">
                  <div className={`kind-mark kind-${item.kind}`}>{kindMarks[item.kind]}</div>
                  <div><span className="mini-kicker dark">{label(item.kind)} · v{item.version ?? "—"}</span><h3>{item.title}</h3><p>{item.category} · {formatTime(item.updated_at)}</p></div>
                  <StatusBadge value={item.status} />
                </div>
                <p className="knowledge-excerpt">{item.content?.slice(0, 170)}{(item.content?.length ?? 0) > 170 ? "…" : ""}</p>
                <div className="knowledge-tags">{item.tags.map((tag) => <span key={tag}>#{tag}</span>)}</div>
                <div className="knowledge-card-footer">
                  <span><i>◇</i>{label(item.scope)} · 所有者 {shortId(item.owner_id, 6)}</span>
                  <div>
                    <button className="text-link" onClick={() => onTrace({ knowledge_item_id: item.id })}>⌁ Trace</button>
                    {item.status === "draft" && item.owner_id === me.user_id && <button className="button dark small" disabled={busy} onClick={() => void publish(item)}>确认发布</button>}
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
