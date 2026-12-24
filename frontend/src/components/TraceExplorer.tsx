import { FormEvent, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { TraceGroup, TraceSpan } from "../types";
import { EmptyState, ErrorBanner, formatTime, label, shortId } from "../ui";

const quickKinds = [
  ["", "全部类型"],
  ["document", "文档处理"],
  ["retrieval", "知识检索"],
  ["analysis", "对齐与 Diff"],
  ["decision", "规则与风险"],
  ["human", "人工复核"],
  ["approval", "审批"],
  ["workflow", "工作流"]
];

export function TraceExplorer({
  initialQuery,
  nonce,
  onOpenReview
}: {
  initialQuery: Record<string, string>;
  nonce: number;
  onOpenReview: (id: string) => void;
}) {
  const [filters, setFilters] = useState({ trace_id: "", review_id: "", kind: "", status: "", document_hash: "", knowledge_item_id: "" });
  const [items, setItems] = useState<TraceGroup[]>([]);
  const [selected, setSelected] = useState<TraceGroup | null>(null);
  const [selectedSpan, setSelectedSpan] = useState<TraceSpan | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function search(nextFilters = filters) {
    setLoading(true);
    setError("");
    const params = new URLSearchParams();
    Object.entries(nextFilters).forEach(([key, value]) => { if (value.trim()) params.set(key, value.trim()); });
    try {
      const payload = await api<{ items: TraceGroup[] }>(`/api/traces?${params.toString()}`);
      setItems(payload.items);
      setSelected(payload.items[0] ?? null);
      setSelectedSpan(payload.items[0]?.spans[0] ?? null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Trace 查询失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    const next = { trace_id: "", review_id: "", kind: "", status: "", document_hash: "", knowledge_item_id: "", ...initialQuery };
    setFilters(next);
    void search(next);
  }, [nonce]);

  function submit(event: FormEvent) {
    event.preventDefault();
    void search();
  }

  const maxDuration = useMemo(
    () => Math.max(1, ...(selected?.spans.map((span) => span.duration_ms ?? 0) ?? [1])),
    [selected]
  );
  const depthMap = useMemo(() => {
    const map = new Map<string, number>();
    const byId = new Map(selected?.spans.map((span) => [span.span_id, span]) ?? []);
    function depth(span: TraceSpan): number {
      if (map.has(span.span_id)) return map.get(span.span_id)!;
      const parent = span.parent_span_id ? byId.get(span.parent_span_id) : undefined;
      const value = parent ? Math.min(4, depth(parent) + 1) : 0;
      map.set(span.span_id, value);
      return value;
    }
    selected?.spans.forEach(depth);
    return map;
  }, [selected]);

  return (
    <div className="page-stack trace-page">
      <section className="page-hero">
        <div><p className="eyebrow dark">OBSERVABILITY & LINEAGE</p><h1>Trace Explorer</h1><p>按 Trace、审查、文件哈希、知识条目和阶段查询。查询范围始终限制在当前用户有权访问的资源内。</p></div>
        {selected && <button className="button dark" onClick={() => void navigator.clipboard?.writeText(selected.trace_id)}>复制 Trace ID</button>}
      </section>
      <ErrorBanner error={error} />

      <form className="panel trace-filters" onSubmit={submit}>
        <label>Trace ID<input value={filters.trace_id} onChange={(event) => setFilters({ ...filters, trace_id: event.target.value })} placeholder="完整或唯一 trace_id" /></label>
        <label>审查编号<input value={filters.review_id} onChange={(event) => setFilters({ ...filters, review_id: event.target.value })} placeholder="review UUID" /></label>
        <label>阶段<select value={filters.kind} onChange={(event) => setFilters({ ...filters, kind: event.target.value })}>{quickKinds.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
        <label>文件 SHA-256<input value={filters.document_hash} onChange={(event) => setFilters({ ...filters, document_hash: event.target.value })} placeholder="原始文件内容哈希" /></label>
        <label>知识条目 ID<input value={filters.knowledge_item_id} onChange={(event) => setFilters({ ...filters, knowledge_item_id: event.target.value })} placeholder="发布与入库 Trace" /></label>
        <div>
          <button className="button primary" disabled={loading}>{loading ? "查询中…" : "查询 Trace →"}</button>
          <button type="button" className="button ghost" onClick={() => { const cleared = { trace_id: "", review_id: "", kind: "", status: "", document_hash: "", knowledge_item_id: "" }; setFilters(cleared); void search(cleared); }}>清除</button>
        </div>
      </form>

      <div className="trace-workbench">
        <section className="panel trace-results">
          <div className="panel-heading compact"><div><h2>Trace 记录</h2><p>{items.length} 条可见链路</p></div></div>
          {items.length === 0 && !loading ? <EmptyState title="没有可见的 Trace" text="调整查询条件，或先执行一次文件审查。" /> : (
            <div className="trace-result-list">
              {items.map((item) => (
                <button key={item.trace_id} className={selected?.trace_id === item.trace_id ? "active" : ""} onClick={() => { setSelected(item); setSelectedSpan(item.spans[0] ?? null); }}>
                  <div className={`trace-status-dot ${item.status}`} />
                  <div><strong>{item.root_name}</strong><span>{shortId(item.trace_id, 14)}</span><small>{item.span_count} spans · {item.duration_ms ? `${item.duration_ms.toFixed(1)} ms` : "进行中"} · {formatTime(item.started_at)}</small></div>
                  <i>→</i>
                </button>
              ))}
            </div>
          )}
        </section>

        {selected && (
          <section className="panel trace-detail">
            <div className="trace-detail-head">
              <div><span className="mini-kicker dark">TRACE</span><h2>{shortId(selected.trace_id, 28)}</h2><p>{selected.resource_type} · {selected.resource_id}</p></div>
              {selected.review_id && <button className="button ghost small" onClick={() => onOpenReview(selected.review_id!)}>打开关联审查 →</button>}
            </div>
            <div className="trace-waterfall">
              <div className="waterfall-head"><span>阶段 / Span</span><span>执行耗时</span></div>
              {selected.spans.map((span, index) => (
                <button key={span.id} className={`waterfall-row ${selectedSpan?.id === span.id ? "active" : ""} status-${span.status}`} onClick={() => setSelectedSpan(span)}>
                  <div style={{ paddingLeft: `${(depthMap.get(span.span_id) ?? 0) * 18}px` }}>
                    <i className={`span-dot ${span.status}`} />
                    <span><b>{span.name}</b><small>{String(index + 1).padStart(2, "0")} · {span.kind}</small></span>
                  </div>
                  <div className="duration-cell"><span className="duration-track"><i style={{ width: `${Math.max(2, ((span.duration_ms ?? 0) / maxDuration) * 100)}%` }} /></span><small>{span.duration_ms != null ? `${span.duration_ms.toFixed(2)} ms` : "进行中"}</small></div>
                </button>
              ))}
            </div>
          </section>
        )}
      </div>

      {selectedSpan && (
        <section className="panel span-inspector">
          <div className="panel-heading compact">
            <div><span className="mini-kicker dark">SPAN INSPECTOR</span><h2>{selectedSpan.name}</h2><p>{selectedSpan.kind} · {selectedSpan.span_id}{selectedSpan.parent_span_id ? ` ← ${selectedSpan.parent_span_id}` : " · root"}</p></div>
            <span className={`status-chip ${selectedSpan.status}`}>{label(selectedSpan.status)}</span>
          </div>
          <div className="inspector-grid">
            <div><span>开始时间</span><strong>{formatTime(selectedSpan.started_at)}</strong></div>
            <div><span>耗时</span><strong>{selectedSpan.duration_ms != null ? `${selectedSpan.duration_ms.toFixed(3)} ms` : "尚未结束"}</strong></div>
            <div><span>资源类型</span><strong>{selectedSpan.resource_type}</strong></div>
            <div><span>资源编号</span><strong>{shortId(selectedSpan.resource_id, 18)}</strong></div>
          </div>
          {selectedSpan.error && <div className="span-error">{selectedSpan.error}</div>}
          <div className="attributes-block"><span>结构化属性</span><pre>{JSON.stringify(selectedSpan.attributes, null, 2)}</pre></div>
        </section>
      )}
    </div>
  );
}
