import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import type { Me, RuleItem } from "../types";
import { EmptyState, ErrorBanner, formatTime, label, StatusBadge } from "../ui";

const severities = [
  ["low", "低 · 10 分"],
  ["medium", "中 · 25 分"],
  ["high", "高 · 50 分"],
  ["critical", "严重 · 75 分"]
];

export function RulesPage({ me }: { me: Me }) {
  const [rules, setRules] = useState<RuleItem[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [showBuilder, setShowBuilder] = useState(false);
  const [name, setName] = useState("");
  const [requirement, setRequirement] = useState("");
  const [category, setCategory] = useState("general");
  const [severity, setSeverity] = useState("medium");
  const [gate, setGate] = useState(false);

  async function load() {
    try {
      setRules((await api<{ items: RuleItem[] }>("/api/rules")).items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "加载规则失败");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function draft(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await api<RuleItem>("/api/rules/draft", {
        method: "POST",
        body: JSON.stringify({
          name,
          requirement,
          category,
          severity,
          gate_required: gate
        })
      });
      setRules((current) => [created, ...current]);
      setName("");
      setRequirement("");
      setNotice(
        created.kind === "deterministic"
          ? `已编译为确定性规则：${created.compile_explanation}`
          : `已保存为模型辅助标准：${created.compile_explanation}`
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "规则编译失败");
    } finally {
      setBusy(false);
    }
  }

  async function publish(rule: RuleItem) {
    setBusy(true);
    setError("");
    try {
      const updated = await api<RuleItem>(`/api/rules/${rule.id}/publish`, { method: "POST" });
      setRules((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(`「${rule.name}」v${rule.version} 已发布。新审查将固定使用此版本。`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "规则发布失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div>
          <p className="eyebrow dark">RULE ENGINE</p>
          <h1>规则与标准</h1>
          <p>编写自然语言要求，系统先判断能否成为确定性规则；无法无歧义计算的要求保留为带证据约束的模型辅助标准。</p>
        </div>
        <button className="button primary" onClick={() => setShowBuilder((value) => !value)}>＋ 编写要求</button>
      </section>
      <ErrorBanner error={error} />
      {notice && <div className="notice-banner"><span>✓</span>{notice}</div>}

      <section className="rule-principles">
        <div><span className="principle-number">A</span><h3>确定性规则</h3><p>如禁止词、必备条款、数值阈值和格式检查。输入事实相同，结果必然相同。</p></div>
        <div><span className="principle-number">B</span><h3>模型辅助标准</h3><p>如“付款安排应公平合理”。模型只提出带证据的发现，不伪装成固定布尔判断。</p></div>
        <div><span className="principle-number">C</span><h3>人工确认后发布</h3><p>模型可起草，但只有管理员确认发布的版本才进入实际审查；草稿永不执行。</p></div>
      </section>

      {showBuilder && (
        <section className="panel rule-builder">
          <div className="panel-heading">
            <div><span className="step-number">ƒ</span><div><h2>将要求编译为审查标准</h2><p>使用引号表达必须或禁止出现的具体措辞，更易得到确定性规则。</p></div></div>
            <button className="icon-button" onClick={() => setShowBuilder(false)}>×</button>
          </div>
          <form onSubmit={draft}>
            <div className="form-grid">
              <label className="field-label">规则名称<input required value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：禁止保证收益" /></label>
              <label className="field-label">风险类别<input value={category} onChange={(event) => setCategory(event.target.value)} placeholder="收益承诺 / 责任边界 / 数据保护" /></label>
              <label className="field-label">严重程度<select value={severity} onChange={(event) => setSeverity(event.target.value)}>{severities.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
              <label className="toggle-label"><input type="checkbox" checked={gate} onChange={(event) => setGate(event.target.checked)} /><span><b>命中后强制转法务复核</b><small>即使总分未达到高风险阈值也进入 Legal Review</small></span></label>
              <label className="field-label wide-field">自然语言要求<textarea required rows={5} value={requirement} onChange={(event) => setRequirement(event.target.value)} placeholder='示例：合同禁止出现“保证收益”“绝对收益”。也可以写：付款安排应当清晰、公平合理。' /></label>
            </div>
            <div className="form-actions"><span className="privacy-hint"><i>ƒ</i> 编译结果先成为个人草稿，不会立即影响线上审查。</span><button className="button primary" disabled={busy}>{busy ? "正在编译…" : "编译为候选标准 →"}</button></div>
          </form>
        </section>
      )}

      <section className="panel table-panel">
        <div className="panel-heading compact"><div><h2>规则目录</h2><p>{rules.filter((rule) => rule.status === "published").length} 条已发布 · {rules.filter((rule) => rule.status === "draft").length} 条草稿</p></div></div>
        {rules.length === 0 ? <EmptyState title="暂无规则" text="编写第一条要求，系统会显示编译结果及原因。" /> : (
          <div className="rules-list">
            {rules.map((rule) => (
              <article className="rule-row" key={rule.id}>
                <div className={`rule-kind ${rule.kind}`}>{rule.kind === "deterministic" ? "ƒx" : "AI"}</div>
                <div className="rule-main">
                  <div><h3>{rule.name}</h3><StatusBadge value={rule.status} /></div>
                  <p>{rule.requirement}</p>
                  <div className="rule-meta"><span>{rule.category}</span><span>{label(rule.kind)}</span><span>v{rule.version}</span><span>{formatTime(rule.created_at)}</span>{rule.gate_required && <b>强制人工</b>}</div>
                  <details><summary>查看编译结果</summary><pre>{JSON.stringify(rule.compiled, null, 2)}</pre></details>
                </div>
                <div className={`rule-severity ${rule.severity}`}><strong>{rule.points}</strong><span>分</span><small>{label(rule.severity)}</small></div>
                {rule.status === "draft" && me.roles.includes("admin") && <button className="button dark small" disabled={busy} onClick={() => void publish(rule)}>确认发布</button>}
                {rule.status === "draft" && !me.roles.includes("admin") && <span className="muted small-copy">等待管理员发布</span>}
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
