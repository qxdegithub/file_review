import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import type { Review } from "../types";
import { EmptyState, ErrorBanner, formatTime, riskClass, StatusBadge } from "../ui";

interface FieldRow {
  key: string;
  name: string;
  type: string;
  description: string;
  required: boolean;
}

const emptyField = (): FieldRow => ({
  key: "",
  name: "",
  type: "string",
  description: "",
  required: false
});

export function ReviewsPage({ onOpen }: { onOpen: (id: string) => void }) {
  const [reviews, setReviews] = useState<Review[]>([]);
  const [loading, setLoading] = useState(true);
  const [showUpload, setShowUpload] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [pack, setPack] = useState("auto");
  const [parentReviewId, setParentReviewId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fields, setFields] = useState<FieldRow[]>([]);

  async function load() {
    setLoading(true);
    try {
      const payload = await api<{ items: Review[] }>("/api/reviews");
      setReviews(payload.items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "加载审查任务失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  function updateField(index: number, patch: Partial<FieldRow>) {
    setFields((current) =>
      current.map((field, fieldIndex) => (fieldIndex === index ? { ...field, ...patch } : field))
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file) {
      setError("请选择需要审查的文件");
      return;
    }
    setBusy(true);
    setError("");
    const body = new FormData();
    body.append("file", file);
    body.append("title", title);
    body.append("pack", pack);
    if (parentReviewId) body.append("parent_review_id", parentReviewId);
    const cleanFields = fields
      .filter((field) => field.name.trim())
      .map((field) => ({
        ...field,
        key: field.key.trim() || `field_${Math.random().toString(36).slice(2, 8)}`
      }));
    body.append("fields_json", JSON.stringify(cleanFields));
    try {
      const review = await api<Review>("/api/reviews", { method: "POST", body });
      setShowUpload(false);
      setTitle("");
      setParentReviewId("");
      setFile(null);
      setFields([]);
      setReviews((current) => [review, ...current]);
      onOpen(review.id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "审查提交失败");
    } finally {
      setBusy(false);
    }
  }

  const counts = {
    all: reviews.length,
    attention: reviews.filter((item) =>
      ["legal_review", "returned", "changes_requested"].includes(item.status)
    ).length,
    approved: reviews.filter((item) => item.status === "approved").length
  };

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div>
          <p className="eyebrow dark">REVIEW WORKSPACE</p>
          <h1>审查任务</h1>
          <p>上传文件后完成解析、字段提取、模板比对与风险分流；你只能看到自己创建或明确分配给自己的任务。</p>
        </div>
        <button className="button primary" onClick={() => setShowUpload((value) => !value)}>
          <span>＋</span> 新建文件审查
        </button>
      </section>

      <ErrorBanner error={error} />

      {showUpload && (
        <section className="panel upload-panel">
          <div className="panel-heading">
            <div>
              <span className="step-number">01</span>
              <div><h2>启动一次可追溯审查</h2><p>选择领域包并按需定义提取字段，留空时合同包会使用内置字段。</p></div>
            </div>
            <button className="icon-button" onClick={() => setShowUpload(false)}>×</button>
          </div>
          <form onSubmit={submit}>
            <div className="form-grid">
              <label className="field-label">
                任务标题
                <input value={title} onChange={(event) => setTitle(event.target.value)} placeholder="例如：采购咨询服务合同审查" />
              </label>
              <label className="field-label">
                领域包
                <select value={pack} onChange={(event) => setPack(event.target.value)}>
                  <option value="auto">自动识别</option>
                  <option value="contract">合同领域包</option>
                  <option value="generic">通用文件包</option>
                </select>
              </label>
              <label className="field-label">
                增量审查基线（可选）
                <select value={parentReviewId} onChange={(event) => setParentReviewId(event.target.value)}>
                  <option value="">无 · 完整审查</option>
                  {reviews.map((review) => (
                    <option key={review.id} value={review.id}>{review.title} · {formatTime(review.created_at)}</option>
                  ))}
                </select>
              </label>
              <label className="field-label file-drop wide-field">
                <span>待审查文件</span>
                <input
                  type="file"
                  onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                  accept=".pdf,.docx,.xlsx,.pptx,.txt,.md,.html,.csv,.tsv,.json,.xml,.eml,.zip,.png,.jpg,.jpeg,.tif,.tiff,.webp,.log"
                />
                <div>
                  <strong>{file ? file.name : "点击选择文件，或拖入支持格式"}</strong>
                  <span>{file ? `${(file.size / 1024).toFixed(1)} KB` : "PDF / Office / 图片 OCR / 邮件 / 文本 / 安全压缩包，最大 25 MB"}</span>
                </div>
              </label>
            </div>

            <div className="field-builder">
              <div className="section-caption">
                <span>提取字段</span>
                <i>系统会将字段定义自动转换为结构化提示词</i>
              </div>
              {fields.map((field, index) => (
                <div className="field-row" key={index}>
                  <input aria-label="字段名称" placeholder="名称，如 甲方" value={field.name} onChange={(event) => updateField(index, { name: event.target.value })} />
                  <input aria-label="字段标识" placeholder="标识，如 party_a" value={field.key} onChange={(event) => updateField(index, { key: event.target.value })} />
                  <select aria-label="字段类型" value={field.type} onChange={(event) => updateField(index, { type: event.target.value })}>
                    <option value="string">文本</option>
                    <option value="date">日期</option>
                    <option value="number">数值</option>
                    <option value="boolean">布尔</option>
                    <option value="table">表格</option>
                  </select>
                  <input aria-label="字段说明" className="description-input" placeholder="字段说明 / 抽取指引" value={field.description} onChange={(event) => updateField(index, { description: event.target.value })} />
                  <label className="check-inline"><input type="checkbox" checked={field.required} onChange={(event) => updateField(index, { required: event.target.checked })} />必填</label>
                  <button type="button" className="icon-button danger" onClick={() => setFields((current) => current.filter((_, item) => item !== index))}>×</button>
                </div>
              ))}
              <button type="button" className="button ghost small" onClick={() => setFields((current) => [...current, emptyField()])}>
                ＋ 添加字段
              </button>
            </div>
            <div className="form-actions">
              <span className="privacy-hint"><i>◇</i> 文件保存在租户私有命名空间；不会进入其他用户的知识检索。</span>
              <button className="button primary" disabled={busy}>
                {busy ? <><span className="spinner small" /> 正在并行审查…</> : "开始审查 →"}
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="metrics-row">
        <div className="metric-card"><span>全部可见任务</span><strong>{counts.all}</strong><small>由账号权限动态限定</small></div>
        <div className="metric-card amber"><span>需要关注</span><strong>{counts.attention}</strong><small>法务复核 / 退回 / 待修改</small></div>
        <div className="metric-card green"><span>已批准</span><strong>{counts.approved}</strong><small>完成审批流转</small></div>
        <div className="metric-card outline"><span>隔离策略</span><strong>私有</strong><small>默认仅创建者可见</small></div>
      </section>

      <section className="panel table-panel">
        <div className="panel-heading compact">
          <div><h2>最近审查</h2><p>风险结果、当前流程状态及完整 Trace 均可进入详情查看。</p></div>
          <button className="button ghost small" onClick={() => void load()}>↻ 刷新</button>
        </div>
        {loading ? (
          <div className="loading-row"><span className="spinner small" /> 加载任务…</div>
        ) : reviews.length === 0 ? (
          <EmptyState
            title="还没有可查看的审查"
            text="上传一份文件开始审查，系统会自动生成 Markdown、规则命中、风险建议和完整 Trace。"
            action={<button className="button primary" onClick={() => setShowUpload(true)}>新建审查</button>}
          />
        ) : (
          <div className="review-list">
            {reviews.map((review) => (
              <button className="review-row" key={review.id} onClick={() => onOpen(review.id)}>
                <div className="file-tile">{review.title.slice(-1).toUpperCase()}</div>
                <div className="review-main">
                  <strong>{review.title}</strong>
                  <span>{review.pack === "contract" ? "合同领域包" : review.pack === "generic" ? "通用文件包" : "自动识别"} · {review.incremental?.enabled ? `增量复审 ${review.reviewed_clause_types?.join("、") || "无变化"}` : "完整审查"} · {formatTime(review.created_at)}</span>
                </div>
                <div className={`score-orb ${riskClass(review.risk_level)}`}>
                  <strong>{review.score ?? "—"}</strong><span>风险分</span>
                </div>
                <div className="risk-label"><b>{review.risk_level ? ({ low: "低", medium: "中", high: "高", critical: "严重" }[review.risk_level] ?? review.risk_level) : "—"}</b><span>风险等级</span></div>
                <StatusBadge value={review.status} />
                <span className="row-arrow">→</span>
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
