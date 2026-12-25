import { useEffect, useMemo, useState } from "react";
import { api, apiBlob, downloadBlob } from "../api";
import type { Finding, Me, Review, ReviewResult } from "../types";
import { ErrorBanner, formatTime, label, riskClass, shortId, StatusBadge } from "../ui";

type DetailTab = "overview" | "markdown" | "fields" | "clauses" | "diff" | "findings";

const tabs: Array<{ id: DetailTab; label: string }> = [
  { id: "overview", label: "审查概览" },
  { id: "markdown", label: "Markdown" },
  { id: "fields", label: "提取字段" },
  { id: "clauses", label: "结构化条款" },
  { id: "diff", label: "逐条 Diff" },
  { id: "findings", label: "风险与建议" }
];

const severityLabels: Record<string, string> = {
  low: "低",
  medium: "中",
  high: "高",
  critical: "严重"
};

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "未提取";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function ReviewDetail({
  reviewId,
  me,
  onBack,
  onTrace
}: {
  reviewId: string;
  me: Me;
  onBack: () => void;
  onTrace: (query: Record<string, string>) => void;
  onChanged: () => void;
}) {
  const [review, setReview] = useState<Review | null>(null);
  const [tab, setTab] = useState<DetailTab>("overview");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [decisionReason, setDecisionReason] = useState("");
  const [resolutionDraft, setResolutionDraft] = useState<Record<string, string>>({});

  async function load() {
    try {
      setReview(await api<Review>(`/api/reviews/${reviewId}`));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "加载审查失败");
    }
  }

  useEffect(() => {
    setReview(null);
    setTab("overview");
    setNotice("");
    void load();
  }, [reviewId]);

  const canLegalReview = Boolean(
    review &&
      me.roles.includes("legal_reviewer") &&
      review.owner_id !== me.user_id &&
      review.status === "legal_review"
  );

  async function download(path: string, filename: string) {
    try {
      downloadBlob(await apiBlob(path), filename);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "下载失败");
    }
  }

  async function resolveFinding(finding: Finding, resolution: "accepted" | "false_positive") {
    const reason = (resolutionDraft[finding.id] ?? "").trim();
    if (!reason) {
      setError("确认或标记误报前请填写审核理由");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const updated = await api<Review>(
        `/api/reviews/${reviewId}/findings/${finding.id}/resolution`,
        {
          method: "POST",
          body: JSON.stringify({ resolution, reason })
        }
      );
      setReview(updated);
      setResolutionDraft((current) => ({ ...current, [finding.id]: "" }));
      setNotice(resolution === "accepted" ? "已确认该风险发现，并重新计算风险分数。" : "已标记为误报，并从当前有效分数中排除。");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "风险处理失败");
    } finally {
      setBusy(false);
    }
  }

  async function legalAction(action: "approve" | "return" | "reject") {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await api<Review>(`/api/reviews/${reviewId}/legal-decision`, {
        method: "POST",
        body: JSON.stringify({ action, reason: decisionReason })
      });
      setReview(updated);
      setDecisionReason("");
      setNotice(
        action === "approve"
          ? "已完成法务复核并转入审批。你的任务访问授权现已结束。"
          : action === "return"
            ? "审查已退回修改。"
            : "审查已拒绝。"
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "法务决定提交失败");
    } finally {
      setBusy(false);
    }
  }

  if (!review && !error) {
    return <div className="loading-row"><span className="spinner small" /> 正在加载审查详情…</div>;
  }
  if (!review) {
    return (
      <div className="page-stack">
        <button className="back-link" onClick={onBack}>← 返回审查任务</button>
        <ErrorBanner error={error} />
      </div>
    );
  }

  const result = review.result;
  return (
    <div className="page-stack detail-page">
      <button className="back-link" onClick={onBack}>← 返回审查任务</button>
      <ErrorBanner error={error} />
      {notice && <div className="notice-banner" role="status"><span>✓</span>{notice}</div>}

      <section className="detail-hero">
        <div className="detail-title">
          <div className="file-tile large">{review.title.slice(-1).toUpperCase()}</div>
          <div>
            <div className="title-line"><h1>{review.title}</h1><StatusBadge value={review.status} /></div>
            <p>{review.pack === "contract" ? "合同领域包" : review.pack === "generic" ? "通用文件包" : "自动识别"} · 创建于 {formatTime(review.created_at)} · <code>{shortId(review.id, 8)}</code></p>
          </div>
        </div>
        <div className="detail-actions">
          <button className="button ghost small" onClick={() => void download(`/api/reviews/${review.id}/original`, "source-file")}>原件</button>
          <button className="button ghost small" onClick={() => void download(`/api/reviews/${review.id}/markdown`, `review-${review.id}.md`)}>下载 Markdown</button>
          <button className="button dark small" onClick={() => onTrace(review.trace_id ? { trace_id: review.trace_id } : { review_id: review.id })}>⌁ 查看 Trace</button>
        </div>
      </section>

      <nav className="tabs" aria-label="审查详情">
        {tabs.map((item) => (
          <button key={item.id} onClick={() => setTab(item.id)} className={tab === item.id ? "active" : ""}>
            {item.label}
            {item.id === "diff" && <i>{result.diff.length}</i>}
            {item.id === "findings" && <i>{result.findings.filter((finding) => finding.status === "active").length}</i>}
          </button>
        ))}
      </nav>

      {tab === "overview" && <OverviewTab review={review} onTrace={onTrace} />}
      {tab === "markdown" && (
        <section className="panel markdown-panel">
          <div className="panel-heading compact">
            <div><h2>带来源定位的 Markdown</h2><p>每个块均包含定位锚点，可回到原文件页码、段落或字符范围。</p></div>
            <span className="tag">text/markdown</span>
          </div>
          <textarea className="markdown-area" readOnly value={result.markdown} spellCheck={false} />
        </section>
      )}
      {tab === "fields" && <FieldsTab result={result} />}
      {tab === "clauses" && <ClausesTab result={result} />}
      {tab === "diff" && <DiffTab result={result} />}
      {tab === "findings" && (
        <FindingsTab
          review={review}
          canReview={canLegalReview}
          busy={busy}
          resolutionDraft={resolutionDraft}
          setResolutionDraft={setResolutionDraft}
          onResolve={resolveFinding}
          decisionReason={decisionReason}
          setDecisionReason={setDecisionReason}
          onLegalAction={legalAction}
        />
      )}

      {review.status !== "legal_review" && (review.result.legal_review || review.result.approval) && (
        <section className="panel outcome-panel">
          <div className="panel-heading compact"><div><h2>人工决定记录</h2><p>决定不会覆盖原始模型与规则结果。</p></div></div>
          <div className="outcome-grid">
            {review.result.legal_review && (
              <div>
                <span>法务复核</span>
                <strong>{label(String(review.result.legal_review.decision))}</strong>
                <p>{String(review.result.legal_review.reason ?? "—")}</p>
              </div>
            )}
            {review.result.approval && (
              <div>
                <span>审批结果</span>
                <strong>{label(String(review.result.approval.decision))}</strong>
                <p>{String(review.result.approval.reason ?? "—")}</p>
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

function OverviewTab({
  review,
  onTrace
}: {
  review: Review;
  onTrace: (query: Record<string, string>) => void;
}) {
  const result = review.result;
  const categories = Object.entries(result.risk?.category_scores ?? {});
  const template = result.template as null | { title: string; version: number; score: number; version_id: string };
  return (
    <div className="overview-grid">
      <section className={`panel risk-card ${riskClass(review.risk_level)}`}>
        <div className="risk-score-hero">
          <div className="big-score">
            <strong>{review.score ?? 0}</strong>
            <span>/ 100</span>
          </div>
          <div>
            <p>综合风险评分</p>
            <h2>{label(review.risk_level)}</h2>
            <span>{review.requires_legal_review ? "需法务人工复核" : "在可接受范围，进入审批"}</span>
          </div>
        </div>
        <div className="risk-meter"><i style={{ width: `${review.score ?? 0}%` }} /></div>
        <div className="risk-breakdown">
          {categories.length ? categories.map(([category, score]) => (
            <div key={category}><span>{category}</span><strong>{score}</strong><i style={{ width: `${Math.min(100, score)}%` }} /></div>
          )) : <p className="muted">没有有效风险发现，计分为 0。</p>}
        </div>
      </section>

      <section className="panel gate-card">
        <span className="mini-kicker dark">ROUTING DECISION</span>
        <h2>{review.requires_legal_review ? "转交 Legal Review" : "自动流转至审批"}</h2>
        {result.gate_reasons.length ? (
          <ul className="reason-list">
            {result.gate_reasons.map((reason) => <li key={reason}><span>!</span>{reason}</li>)}
          </ul>
        ) : (
          <p className="calm-note"><span>✓</span> 未命中高风险或强制人工规则，风险分处于可接受范围。</p>
        )}
        <button className="text-link" onClick={() => onTrace({ trace_id: result.trace_id })}>查看分流 Trace <span>→</span></button>
      </section>

      {result.incremental?.enabled && (
        <section className="panel incremental-card">
          <div className="panel-heading compact">
            <div><h2>增量复审范围</h2><p>仅对父版本中发生事实变化的条款重新执行规则；全局完整性规则不重复计分。</p></div>
            <span className="badge badge-modified">INCREMENTAL</span>
          </div>
          <div className="incremental-scope">
            <div><span>本次复审</span><strong>{result.incremental.reviewed_clause_types.join("、") || "未发现事实变化"}</strong></div>
            <div><span>未变化条款</span><strong>{result.incremental.unchanged_clause_types.join("、") || "—"}</strong></div>
            <div><span>文字变化</span><strong>{result.incremental.text_changed_clause_types.join("、") || "—"}</strong></div>
          </div>
          {result.incremental.changes.filter((change) => change.change_type !== "unchanged").map((change) => (
            <div className="incremental-change" key={change.clause_type}>
              <b>{change.clause_type}</b>
              <span className="badge badge-modified">{change.change_type}</span>
              <code>{JSON.stringify(change.before)} → {JSON.stringify(change.after)}</code>
            </div>
          ))}
        </section>
      )}

      <section className="panel evidence-overview">
        <div className="panel-heading compact"><div><h2>检索与模板依据</h2><p>本次审查固定的知识版本与匹配结果。</p></div></div>
        <div className="evidence-columns">
          <div>
            <span className="mini-kicker dark">STANDARD TEMPLATE</span>
            {template ? (
              <><h3>{template.title} <small>v{template.version}</small></h3><p>匹配分数 {Number(template.score).toFixed(3)} · {shortId(template.version_id)}</p></>
            ) : <><h3>未找到可靠模板</h3><p>不将缺少模板解释为无风险。</p></>}
          </div>
          <div>
            <span className="mini-kicker dark">POLICY & PLAYBOOK</span>
            {result.policy_hits.length ? result.policy_hits.slice(0, 3).map((hit) => (
              <p key={String(hit.version_id)}><b>{String(hit.title)}</b> <small>v{String(hit.version)} · {Number(hit.score).toFixed(3)}</small></p>
            )) : <p>没有检索到规范依据，相关判断需人工确认。</p>}
          </div>
          <div>
            <span className="mini-kicker dark">FIELD PROMPT</span>
            <p>抽取模式 <b>{String(result.extraction_prompt.mode ?? "heuristic")}</b></p>
            <p>模型 <b>{String(result.extraction_prompt.model ?? "本地可解释抽取")}</b></p>
            <p><small>提示词由字段模式自动生成，无证据值不会进入规则判断。</small></p>
          </div>
        </div>
      </section>

      <section className="panel timeline-mini">
        <div className="panel-heading compact"><div><h2>审查执行链</h2><p>业务血缘与运行观测由同一个 Trace 串联。</p></div></div>
        <div className="mini-chain">
          <span>解析</span><i>→</i><span>并行检索</span><i>→</i><span>字段抽取</span><i>→</i><span>Clause Diff</span><i>→</i><span>确定性规则</span><i>→</i><span>风险计分</span><i>→</i><span>{review.requires_legal_review ? "法务复核" : "审批"}</span>
        </div>
      </section>
    </div>
  );
}

function FieldsTab({ result }: { result: ReviewResult }) {
  return (
    <div className="field-cards">
      {result.extraction.fields.map((field) => (
        <section className="panel extracted-card" key={field.key}>
          <div className="extracted-head">
            <div><span className="mini-kicker dark">{field.type}{field.required ? " · REQUIRED" : ""}</span><h3>{field.name}</h3><code>{field.key}</code></div>
            <StatusBadge value={field.status === "found" ? "found" : field.status === "ambiguous" ? "ambiguous" : "not_found"} />
          </div>
          <div className="extracted-value">{displayValue(field.value)}</div>
          {field.evidence.length ? (
            <div className="field-evidence">
              {field.evidence.map((item, index) => (
                <blockquote key={index}>“{item.quote}” <small>{item.locator ? JSON.stringify(item.locator) : "无定位"}</small></blockquote>
              ))}
            </div>
          ) : <p className="muted">原文没有可核验证据，因此保持未知。</p>}
        </section>
      ))}
    </div>
  );
}

const clauseTypeLabels: Record<string, string> = {
  payment: "付款",
  liability: "责任限制",
  ip: "知识产权",
  renewal: "续约",
  termination: "终止 / 解除",
  jurisdiction: "争议解决",
  data_protection: "数据保护",
  confidentiality: "保密",
  force_majeure: "不可抗力",
  general: "通用"
};

function ClausesTab({ result }: { result: ReviewResult }) {
  const clauses = result.clauses ?? [];
  if (clauses.length === 0) {
    return <div className="panel"><p className="muted panel-pad">当前版本没有可结构化的合同条款。</p></div>;
  }
  const changed = new Set(result.incremental?.changed_clause_types ?? []);
  return (
    <div className="clause-intelligence">
      <div className="clause-summary-strip">
        <div><span>识别条款</span><strong>{clauses.length}</strong></div>
        <div><span>领域条款类型</span><strong>{clauses.filter((clause) => clause.clause_type !== "general").length}</strong></div>
        <div><span>本次事实变化</span><strong>{result.incremental?.changed_clause_types.length ?? 0}</strong></div>
        <div><span>跨版本复审</span><strong>{result.incremental?.enabled ? "增量" : "完整"}</strong></div>
      </div>
      <div className="clause-grid">
        {clauses.map((clause) => (
          <article className={`panel clause-card ${changed.has(clause.clause_type) ? "changed" : ""}`} key={clause.id}>
            <div className="clause-card-head">
              <div>
                <span className="mini-kicker dark">{clause.clause_type.toUpperCase()}</span>
                <h3>{clause.heading || clauseTypeLabels[clause.clause_type] || "合同条款"}</h3>
              </div>
              <div className="clause-tags">
                <span>{clauseTypeLabels[clause.clause_type] ?? clause.clause_type}</span>
                {changed.has(clause.clause_type) && <b>CHANGED</b>}
              </div>
            </div>
            <p>{clause.text}</p>
            {Object.keys(clause.normalized).length > 0 ? (
              <div className="normalized-facts">
                {Object.entries(clause.normalized).map(([key, value]) => (
                  <div key={key}><span>{key}</span><strong>{value === null || value === undefined ? "未知" : String(value)}</strong></div>
                ))}
              </div>
            ) : <small className="muted">通用条款，无领域归一化字段。</small>}
            <div className="clause-locator">{JSON.stringify(clause.locator)}</div>
          </article>
        ))}
      </div>
    </div>
  );
}

function DiffTab({ result }: { result: ReviewResult }) {
  const counts = useMemo(() => {
    const value: Record<string, number> = {};
    for (const row of result.diff) value[row.status] = (value[row.status] ?? 0) + 1;
    return value;
  }, [result.diff]);
  return (
    <section className="panel diff-panel">
      <div className="diff-summary">
        <div><h2>与「{String((result.template as { title?: string } | null)?.title ?? "匹配模板")}」逐条比对</h2><p>相似度与对齐结果属于审查辅助，不代表法律结论。</p></div>
        <div className="diff-legend">
          {Object.entries(counts).map(([status, count]) => <StatusBadge key={status} value={status}><span>{label(status)} {count}</span></StatusBadge>)}
        </div>
      </div>
      {result.diff.length === 0 ? <p className="muted panel-pad">未找到可靠模板或模板没有可对齐条款。</p> : (
        <div className="diff-table">
          <div className="diff-header"><span>模板标准条款</span><span>提交文件对应条款</span><span>结论</span></div>
          {result.diff.map((row) => (
            <div className={`diff-row diff-${row.status}`} key={row.id}>
              <div><small>模板 · {row.template_locator ? JSON.stringify(row.template_locator) : "—"}</small><p>{row.template_text ?? "—"}</p></div>
              <div><small>文件 · {row.document_locator ? JSON.stringify(row.document_locator) : "—"}</small><p>{row.document_text ?? <i>此处没有对应内容</i>}</p></div>
              <div><StatusBadge value={row.status} /><small>相似度 {row.similarity ? `${Math.round(row.similarity * 100)}%` : "—"}</small><small>实质程度 {row.materiality}</small></div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function FindingsTab({
  review,
  canReview,
  busy,
  resolutionDraft,
  setResolutionDraft,
  onResolve,
  decisionReason,
  setDecisionReason,
  onLegalAction
}: {
  review: Review;
  canReview: boolean;
  busy: boolean;
  resolutionDraft: Record<string, string>;
  setResolutionDraft: (updater: (current: Record<string, string>) => Record<string, string>) => void;
  onResolve: (finding: Finding, resolution: "accepted" | "false_positive") => void;
  decisionReason: string;
  setDecisionReason: (value: string) => void;
  onLegalAction: (action: "approve" | "return" | "reject") => void;
}) {
  const result = review.result;
  return (
    <div className="findings-layout">
      <div className="findings-list">
        {result.findings.length === 0 && <div className="panel calm-card"><span>✓</span><div><h3>没有规则命中</h3><p>当前有效发现为 0，但仍需按流程完成审批。</p></div></div>}
        {result.findings.map((finding, index) => (
          <article className={`panel finding-card finding-${finding.status} severity-${finding.severity}`} key={finding.id}>
            <div className="finding-head">
              <div className="finding-index">{String(index + 1).padStart(2, "0")}</div>
              <div><div className="finding-tags"><span className={`severity severity-${finding.severity}`}>{severityLabels[finding.severity]}风险</span><span>{finding.rule_code ?? finding.category}</span>{finding.gate_required && <span className="gate-tag">强制人工</span>}</div><h3>{finding.rule_name}</h3></div>
              <div className="finding-points"><strong>{finding.status === "active" ? `+${finding.points}` : "0"}</strong><span>{label(finding.status)}</span></div>
            </div>
            <p className="finding-explanation">{finding.explanation}</p>
            <div className="evidence-list">
              {finding.evidence.map((item, evidenceIndex) => (
                <blockquote key={evidenceIndex}><span>{item.missing ? "模板缺失内容" : "原文证据"}</span>“{item.quote}”{item.locator && <small>{JSON.stringify(item.locator)}</small>}</blockquote>
              ))}
            </div>
            {finding.basis.length > 0 && (
              <div className="basis-row"><span>判断依据</span>{finding.basis.map((basis, basisIndex) => <i key={basisIndex}>{String(basis.title ?? basis.kind ?? "知识依据")} · v{String(basis.version ?? "—")}</i>)}</div>
            )}
            {finding.suggestion && (
              <div className="suggestion-box">
                <span className="mini-kicker dark">RECOMMENDED WORDING</span>
                <h4>{finding.suggestion.summary}</h4>
                <p>{finding.suggestion.recommended_wording}</p>
                <button className="button ghost small" onClick={() => void navigator.clipboard?.writeText(finding.suggestion?.recommended_wording ?? "")}>复制建议措辞</button>
              </div>
            )}
            {canReview && finding.status === "active" && (
              <div className="resolution-box">
                <input placeholder="填写确认或误报理由（必填）" value={resolutionDraft[finding.id] ?? ""} onChange={(event) => setResolutionDraft((current) => ({ ...current, [finding.id]: event.target.value }))} />
                <button className="button ghost small" disabled={busy} onClick={() => onResolve(finding, "accepted")}>确认发现</button>
                <button className="button subtle-danger small" disabled={busy} onClick={() => onResolve(finding, "false_positive")}>标记误报</button>
              </div>
            )}
          </article>
        ))}
      </div>
      <aside className="findings-aside">
        <section className="panel sidebar-summary">
          <span className="mini-kicker dark">RISK SUMMARY</span>
          <div className={`aside-score ${riskClass(review.risk_level)}`}><strong>{review.score ?? 0}</strong><span>{label(review.risk_level)}</span></div>
          <ul>
            {Object.entries(result.risk?.category_scores ?? {}).map(([category, score]) => <li key={category}><span>{category}</span><b>{score}</b></li>)}
          </ul>
        </section>
        {result.review_items.length > 0 && (
          <section className="panel review-items">
            <span className="mini-kicker dark">NEEDS CONFIRMATION</span>
            <h3>模型辅助标准</h3>
            {result.review_items.map((item, index) => <p key={index}><b>{String(item.name)}</b><br />{String(item.explanation)}</p>)}
          </section>
        )}
        {canReview && (
          <section className="panel legal-panel">
            <span className="mini-kicker dark">LEGAL REVIEW</span>
            <h3>法务复核决定</h3>
            <p>分数保持不变；批准带风险文件必须填写理由，决定后任务访问授权结束。</p>
            <textarea placeholder="接受理由 / 退回或拒绝原因…" value={decisionReason} onChange={(event) => setDecisionReason(event.target.value)} />
            <button className="button primary wide" disabled={busy} onClick={() => onLegalAction("approve")}>批准并转审批 →</button>
            <div className="split-actions">
              <button className="button ghost small" disabled={busy} onClick={() => onLegalAction("return")}>退回修改</button>
              <button className="button subtle-danger small" disabled={busy} onClick={() => onLegalAction("reject")}>拒绝</button>
            </div>
          </section>
        )}
      </aside>
    </div>
  );
}
