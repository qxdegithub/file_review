import type { ReactNode } from "react";

export const statusLabels: Record<string, string> = {
  running: "执行中",
  legal_review: "待法务复核",
  approval_pending: "待审批",
  approved: "已批准",
  rejected: "已拒绝",
  returned: "已退回",
  changes_requested: "待修改",
  failed: "执行失败",
  draft: "草稿",
  published: "已发布",
  private: "个人私有",
  team: "团队共享",
  tenant: "组织共享",
  equal: "一致",
  modified: "已修改",
  missing: "缺失",
  added: "新增",
  active: "待确认",
  false_positive: "已标记误报",
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  critical: "严重风险",
  found: "已提取",
  missing_field: "未找到",
  ambiguous: "待确认",
  not_found: "未找到",
  resolved: "已解决",
  investigating: "分析中",
  open: "待处理",
  deterministic: "确定性规则",
  criterion: "模型辅助标准",
  template: "文件模板",
  policy: "规范 / 政策",
  handbook: "审核手册",
  rule_source: "规则来源"
};

export function label(value: string | null | undefined): string {
  if (!value) return "—";
  return statusLabels[value] ?? value;
}

export function StatusBadge({
  value,
  children
}: {
  value: string;
  children?: ReactNode;
}) {
  return <span className={`badge badge-${value}`}>{children ?? label(value)}</span>;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(date);
}

export function shortId(value: string | null | undefined, size = 10): string {
  if (!value) return "—";
  return value.length > size ? `${value.slice(0, size)}…` : value;
}

export function riskClass(level: string | null | undefined): string {
  return `risk-${level ?? "none"}`;
}

export function ErrorBanner({ error }: { error: string }) {
  if (!error) return null;
  return (
    <div className="error-banner" role="alert">
      <span>!</span>
      {error}
    </div>
  );
}

export function EmptyState({
  title,
  text,
  action
}: {
  title: string;
  text: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <div className="empty-mark">◎</div>
      <h3>{title}</h3>
      <p>{text}</p>
      {action}
    </div>
  );
}

export function JsonBlock({ value }: { value: unknown }) {
  return <pre className="json-block">{JSON.stringify(value, null, 2)}</pre>;
}
