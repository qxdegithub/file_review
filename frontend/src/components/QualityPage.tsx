import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import type { BadCase, EvaluationResult, EvaluationRun, Review } from "../types";
import { EmptyState, ErrorBanner, formatTime, riskClass, shortId, StatusBadge } from "../ui";

export function QualityPage() {
  const [run, setRun] = useState<EvaluationRun | null>(null);
  const [badCases, setBadCases] = useState<BadCase[]>([]);
  const [reviews, setReviews] = useState<Review[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("clause_extraction");
  const [description, setDescription] = useState("");
  const [sourceReview, setSourceReview] = useState("");
  const [resolutions, setResolutions] = useState<Record<string, string>>({});

  async function load() {
    try {
      const [cases, reviewList] = await Promise.all([
        api<{ items: BadCase[] }>("/api/bad-cases"),
        api<{ items: Review[] }>("/api/reviews")
      ]);
      setBadCases(cases.items);
      setReviews(reviewList.items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "加载质量数据失败");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function runEvaluation() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api<EvaluationRun>("/api/evals/run", { method: "POST" });
      setRun(result);
      setNotice(`评估 ${result.run_id} 完成：${result.passed}/${result.total} 通过。`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Golden Evaluation 执行失败");
    } finally {
      setBusy(false);
    }
  }

  async function createBadCase(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const created = await api<BadCase>("/api/bad-cases", {
        method: "POST",
        body: JSON.stringify({
          title,
          category,
          description,
          source_review_id: sourceReview || null
        })
      });
      setBadCases((current) => [created, ...current]);
      setTitle("");
      setDescription("");
      setSourceReview("");
      setNotice("Bad Case 已保存。它只对创建者可见，不会进入其他用户的数据范围。");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Bad Case 创建失败");
    } finally {
      setBusy(false);
    }
  }

  async function resolveBadCase(item: BadCase) {
    const resolution = (resolutions[item.id] ?? "").trim();
    if (!resolution) {
      setError("标记为已解决前必须填写治理方案");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const updated = await api<BadCase>(`/api/bad-cases/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: "resolved", resolution })
      });
      setBadCases((current) => current.map((entry) => (entry.id === item.id ? updated : entry)));
      setResolutions((current) => ({ ...current, [item.id]: "" }));
      setNotice("Bad Case 已关闭，治理方案已写入审计记录。");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Bad Case 更新失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-stack quality-page">
      <section className="page-hero">
        <div>
          <p className="eyebrow dark">QUALITY & EVALUATION</p>
          <h1>质量评估</h1>
          <p>用固定 Golden 输入验证稳定规则编号、条款归一化、风险等级和人工分流命中情况，并把误报、漏检沉淀为可追踪的 Bad Case。</p>
        </div>
        <button className="button primary" onClick={() => void runEvaluation()} disabled={busy}>
          {busy ? "正在执行…" : "▶ 运行 Golden Evaluation"}
        </button>
      </section>
      <ErrorBanner error={error} />
      {notice && <div className="notice-banner" role="status"><span>✓</span>{notice}</div>}

      <section className="panel evaluation-panel">
        <div className="panel-heading compact">
          <div>
            <h2>规则目录回归</h2>
            <p>固定规则目录 contract-v1；每个用例都显示原始输入、预期和实际结果。</p>
          </div>
          {run && (
            <div className="evaluation-score">
              <strong>{run.passed}/{run.total}</strong>
              <span>{run.rule_catalog_version}</span>
            </div>
          )}
        </div>
        {!run ? (
          <EmptyState
            title="尚未执行 Golden Evaluation"
            text="运行后会逐例展示合同输入、条款归一化结果、命中规则编号、预期风险等级与实际风险等级。"
            action={<button className="button primary" onClick={() => void runEvaluation()}>运行评估</button>}
          />
        ) : (
          <div className="evaluation-list">
            {run.results.map((caseResult) => (
              <EvaluationCard key={caseResult.id} item={caseResult} />
            ))}
          </div>
        )}
      </section>

      <section className="badcase-layout">
        <form className="panel badcase-form" onSubmit={createBadCase}>
          <div className="panel-heading compact">
            <div><h2>记录 Bad Case</h2><p>反馈默认个人私有；关联审查也必须属于当前用户或已授权任务。</p></div>
          </div>
          <div className="badcase-form-body">
            <label className="field-label">标题<input required value={title} onChange={(event) => setTitle(event.target.value)} placeholder="例如：付款天数归一化遗漏" /></label>
            <label className="field-label">分类
              <select value={category} onChange={(event) => setCategory(event.target.value)}>
                <option value="clause_extraction">条款抽取 / 归一化</option>
                <option value="retrieval">检索召回</option>
                <option value="rule">规则误报 / 漏报</option>
                <option value="prompt">提示词 / 模型输出</option>
                <option value="workflow">流程 / 人工分流</option>
              </select>
            </label>
            <label className="field-label wide-field">来源审查（可选）
              <select value={sourceReview} onChange={(event) => setSourceReview(event.target.value)}>
                <option value="">不关联审查</option>
                {reviews.map((review) => <option key={review.id} value={review.id}>{review.title} · {shortId(review.id, 8)}</option>)}
              </select>
            </label>
            <label className="field-label wide-field">问题描述
              <textarea required rows={4} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="说明输入、预期行为、实际行为及影响…" />
            </label>
            <button className="button dark" disabled={busy}>保存 Bad Case</button>
          </div>
        </form>

        <section className="panel badcase-list-panel">
          <div className="panel-heading compact"><div><h2>我的 Bad Case</h2><p>{badCases.length} 项 · 仅当前用户可见</p></div></div>
          {badCases.length === 0 ? <EmptyState title="暂无 Bad Case" text="将实际审查中发现的问题记录下来，便于持续校准规则和提取器。" /> : (
            <div className="badcase-list">
              {badCases.map((item) => (
                <article className="badcase-card" key={item.id}>
                  <div className="badcase-head">
                    <div><span className="mini-kicker dark">{item.category} · {formatTime(item.created_at)}</span><h3>{item.title}</h3></div>
                    <StatusBadge value={item.status} />
                  </div>
                  <p>{item.description}</p>
                  {item.source_review_id && <small>来源审查 {shortId(item.source_review_id, 12)}</small>}
                  {item.status === "resolved" ? (
                    <div className="badcase-resolution"><b>治理方案</b><span>{item.resolution}</span></div>
                  ) : (
                    <div className="resolution-box">
                      <input placeholder="填写治理方案后关闭" value={resolutions[item.id] ?? ""} onChange={(event) => setResolutions((current) => ({ ...current, [item.id]: event.target.value }))} />
                      <button className="button dark small" disabled={busy} onClick={() => void resolveBadCase(item)}>标记已解决</button>
                    </div>
                  )}
                </article>
              ))}
            </div>
          )}
        </section>
      </section>
    </div>
  );
}

function EvaluationCard({ item }: { item: EvaluationResult }) {
  return (
    <article className={`evaluation-card ${item.passed ? "passed" : "failed"}`}>
      <div className="evaluation-card-head">
        <div className="evaluation-id">{item.id}</div>
        <div><h3>{item.title}</h3><p>预期 {item.expected.risk_level} · {item.expected.requires_legal_review ? "需法务" : "自动审批"} · 必要规则 {item.expected.required_issue ?? "无"}</p></div>
        <span className={`evaluation-result ${item.passed ? "pass" : "fail"}`}>{item.passed ? "PASS" : "FAIL"}</span>
      </div>
      <div className="evaluation-columns">
        <div><span className="mini-kicker dark">INPUT</span><pre>{item.input_preview}</pre></div>
        <div>
          <span className="mini-kicker dark">ACTUAL</span>
          <div className="evaluation-actual">
            <div className={riskClass(item.actual.risk_level)}><span>风险</span><strong>{item.actual.risk_level} / {item.actual.score}</strong></div>
            <div><span>人工复核</span><strong>{item.actual.requires_legal_review ? "是" : "否"}</strong></div>
            <div><span>命中规则</span><strong>{item.actual.issue_codes.join("、") || "无"}</strong></div>
          </div>
          <div className="evaluation-facts">
            {item.actual.clauses.map((clause) => <code key={clause.clause_type}>{clause.clause_type}: {JSON.stringify(clause.normalized)}</code>)}
          </div>
        </div>
      </div>
    </article>
  );
}
