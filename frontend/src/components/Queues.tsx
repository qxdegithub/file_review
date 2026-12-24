import { useEffect, useState } from "react";
import { api } from "../api";
import type { Review } from "../types";
import { EmptyState, ErrorBanner, formatTime, riskClass, StatusBadge } from "../ui";

export function LegalQueuePage({ onOpen }: { onOpen: (id: string) => void }) {
  const [items, setItems] = useState<Review[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    api<{ items: Review[] }>("/api/legal/tasks")
      .then((payload) => setItems(payload.items))
      .catch((reason) => setError(reason instanceof Error ? reason.message : "加载法务队列失败"));
  }, []);
  return (
    <div className="page-stack">
      <section className="page-hero">
        <div><p className="eyebrow dark">HUMAN LEGAL REVIEW</p><h1>法务复核</h1><p>这里只显示明确分配给你的任务。确认、误报、退回与批准都会进入同一审查 Trace。</p></div>
      </section>
      <ErrorBanner error={error} />
      <section className="panel table-panel">
        <div className="panel-heading compact"><div><h2>待处理任务</h2><p>{items.length} 项需要人工判断</p></div></div>
        {items.length === 0 ? <EmptyState title="目前没有需要法务复核的任务" text="自动流程会把高风险或规则要求人工介入的文件分配到这里。" /> : (
          <div className="review-list">
            {items.map((review) => <ReviewQueueRow key={review.id} review={review} onOpen={onOpen} />)}
          </div>
        )}
      </section>
    </div>
  );
}

function ReviewQueueRow({ review, onOpen }: { review: Review; onOpen: (id: string) => void }) {
  return (
    <button className="review-row" onClick={() => onOpen(review.id)}>
      <div className="file-tile law">{review.title.slice(-1).toUpperCase()}</div>
      <div className="review-main"><strong>{review.title}</strong><span>需处理 · {formatTime(review.updated_at)} · {review.result.gate_reasons[0] ?? "规则要求人工"}</span></div>
      <div className={`score-orb ${riskClass(review.risk_level)}`}><strong>{review.score}</strong><span>风险分</span></div>
      <StatusBadge value={review.status} /><span className="row-arrow">→</span>
    </button>
  );
}

interface ApprovalTask {
  id: string;
  status: string;
  created_at: string;
  review: Review;
}

export function ApprovalsPage({ onOpen }: { onOpen: (id: string) => void }) {
  const [items, setItems] = useState<ApprovalTask[]>([]);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");

  async function load() {
    try {
      setItems((await api<{ items: ApprovalTask[] }>("/api/approvals")).items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "加载审批队列失败");
    }
  }
  useEffect(() => { void load(); }, []);

  async function decide(task: ApprovalTask, decision: string) {
    setError("");
    setNotice("");
    setBusy(task.id);
    try {
      await api(`/api/approvals/${task.id}/decision`, {
        method: "POST",
        body: JSON.stringify({ decision, reason: reasons[task.id] ?? "" })
      });
      setItems((current) => current.filter((item) => item.id !== task.id));
      setNotice(`「${task.review.title}」的审批决定已记录，审批任务授权结束。`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "审批决定提交失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div><p className="eyebrow dark">APPROVAL QUEUE</p><h1>审批队列</h1><p>低风险且无需法务介入的文件直接流转到这里；法务批准后也会进入审批。</p></div>
      </section>
      <ErrorBanner error={error} />
      {notice && <div className="notice-banner"><span>✓</span>{notice}</div>}
      {items.length === 0 ? <section className="panel"><EmptyState title="审批队列已清空" text="当前没有等待你处理的审批任务。" /></section> : (
        <div className="approval-grid">
          {items.map((task) => (
            <article className="panel approval-card" key={task.id}>
              <div className="approval-head">
                <div><span className="mini-kicker dark">AWAITING DECISION · {formatTime(task.created_at)}</span><h2>{task.review.title}</h2></div>
                <div className={`score-orb ${riskClass(task.review.risk_level)}`}><strong>{task.review.score}</strong><span>风险分</span></div>
              </div>
              <div className="approval-facts">
                <div><span>风险等级</span><StatusBadge value={task.review.risk_level ?? "low"} /></div>
                <div><span>发现数量</span><strong>{task.review.result.summary.finding_count}</strong></div>
                <div><span>复核路径</span><strong>{task.review.result.legal_review ? "法务已批准" : "自动分流"}</strong></div>
              </div>
              {task.review.result.gate_reasons.length > 0 && <div className="approval-reasons">{task.review.result.gate_reasons.map((reason) => <p key={reason}>· {reason}</p>)}</div>}
              <textarea placeholder="审批意见（拒绝或要求修改时必填）" value={reasons[task.id] ?? ""} onChange={(event) => setReasons((current) => ({ ...current, [task.id]: event.target.value }))} />
              <div className="approval-actions">
                <button className="button ghost small" onClick={() => onOpen(task.review.id)}>查看完整审查</button>
                <div>
                  <button className="button ghost small" disabled={busy === task.id} onClick={() => void decide(task, "changes_requested")}>要求修改</button>
                  <button className="button subtle-danger small" disabled={busy === task.id} onClick={() => void decide(task, "rejected")}>拒绝</button>
                  <button className="button primary small" disabled={busy === task.id} onClick={() => void decide(task, "approved")}>批准</button>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
