import { FormEvent, useEffect, useState } from "react";
import { api, ApiError, getToken, setToken } from "./api";
import type { Me, Role } from "./types";
import { ApprovalsPage, LegalQueuePage } from "./components/Queues";
import { KnowledgePage } from "./components/KnowledgePage";
import { QualityPage } from "./components/QualityPage";
import { ReviewDetail } from "./components/ReviewDetail";
import { ReviewsPage } from "./components/ReviewsPage";
import { RulesPage } from "./components/RulesPage";
import { TraceExplorer } from "./components/TraceExplorer";
import { EmptyState, ErrorBanner } from "./ui";

type Page = "reviews" | "knowledge" | "rules" | "quality" | "legal" | "approvals" | "traces";

const navItems: Array<{ page: Page; label: string; mark: string; roles?: Role[] }> = [
  { page: "reviews", label: "审查任务", mark: "▤" },
  { page: "knowledge", label: "知识库", mark: "◫" },
  { page: "rules", label: "规则与标准", mark: "⌘" },
  { page: "quality", label: "质量评估", mark: "◎" },
  { page: "legal", label: "法务复核", mark: "⚖", roles: ["legal_reviewer"] },
  { page: "approvals", label: "审批队列", mark: "✓", roles: ["approver"] },
  { page: "traces", label: "Trace Explorer", mark: "⌁" }
];

const roleLabels: Record<Role, string> = {
  user: "业务用户",
  legal_reviewer: "法务审核员",
  approver: "审批人",
  admin: "知识管理员"
};

interface DemoAccount {
  email: string;
  display_name: string;
  tenant: string;
  role: Role;
}

function LoginPage({ onLogin }: { onLogin: (token: string) => Promise<void> }) {
  const [email, setEmail] = useState("alice@demo.local");
  const [password, setPassword] = useState("demo-password");
  const [accounts, setAccounts] = useState<DemoAccount[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<{ items: DemoAccount[] }>("/api/auth/demo-accounts")
      .then((payload) => setAccounts(payload.items))
      .catch(() => setAccounts([]));
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await api<{ access_token: string }>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password })
      });
      await onLogin(result.access_token);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "登录失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-shell">
      <section className="login-story">
        <div className="brand-lockup light">
          <div className="brand-mark">FR</div>
          <div>
            <strong>File Review</strong>
            <span>可追溯文件审查台</span>
          </div>
        </div>
        <div className="story-copy">
          <p className="eyebrow">TRACEABLE · ISOLATED · EXPLAINABLE</p>
          <h1>
            每一份文件，
            <br />
            都有可核验的审查轨迹。
          </h1>
          <p>
            从格式解析、字段证据、模板 Diff 到规则计分与法务复核。
            用户私有是默认边界，每次共享都有明确授权。
          </p>
        </div>
        <div className="story-steps">
          <span><b>01</b> 解析与定位</span>
          <span><b>02</b> 并行检索</span>
          <span><b>03</b> 规则与风险</span>
          <span><b>04</b> 人工决定</span>
        </div>
      </section>
      <section className="login-panel">
        <form className="login-card" onSubmit={submit}>
          <div className="login-heading">
            <span className="mini-kicker">SECURE CONSOLE</span>
            <h2>登录工作台</h2>
            <p>使用演示账号体验业务用户、法务与审批人的隔离视图。</p>
          </div>
          <ErrorBanner error={error} />
          <label className="field-label">
            工作邮箱
            <input value={email} onChange={(event) => setEmail(event.target.value)} type="email" autoComplete="username" />
          </label>
          <label className="field-label">
            密码
            <input value={password} onChange={(event) => setPassword(event.target.value)} type="password" autoComplete="current-password" />
          </label>
          <button className="button primary wide" disabled={busy}>
            {busy ? "验证身份…" : "进入审查台"} <span>→</span>
          </button>
          {accounts.length > 0 && (
            <div className="demo-accounts">
              <div className="section-caption"><span>演示身份</span><i>密码均为 demo-password</i></div>
              <div className="account-grid">
                {accounts.map((account) => (
                  <button
                    type="button"
                    className={`account-chip ${email === account.email ? "selected" : ""}`}
                    key={account.email}
                    onClick={() => setEmail(account.email)}
                  >
                    <strong>{account.display_name.split(" · ")[0]}</strong>
                    <span>{roleLabels[account.role]} · {account.tenant}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </form>
      </section>
    </main>
  );
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [booting, setBooting] = useState(Boolean(getToken()));
  const [page, setPage] = useState<Page>("reviews");
  const [selectedReview, setSelectedReview] = useState<string | null>(null);
  const [traceQuery, setTraceQuery] = useState<Record<string, string>>({});
  const [traceNonce, setTraceNonce] = useState(0);
  const [error, setError] = useState("");

  async function loadMe() {
    if (!getToken()) return;
    setBooting(true);
    try {
      setMe(await api<Me>("/api/auth/me"));
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) setToken(null);
      else setError(reason instanceof Error ? reason.message : "无法连接服务");
    } finally {
      setBooting(false);
    }
  }

  useEffect(() => {
    void loadMe();
  }, []);

  async function login(token: string) {
    setToken(token);
    await loadMe();
  }

  function logout() {
    setToken(null);
    setMe(null);
    setSelectedReview(null);
  }

  function navigate(next: Page) {
    setPage(next);
    setSelectedReview(null);
    setError("");
  }

  function openTrace(query: Record<string, string>) {
    setTraceQuery(query);
    setTraceNonce((value) => value + 1);
    setPage("traces");
    setSelectedReview(null);
  }

  if (booting && !me) {
    return <div className="boot-screen"><div className="spinner" /><span>正在恢复安全工作区…</span></div>;
  }
  if (!me) return <LoginPage onLogin={login} />;

  const visibleNav = navItems.filter(
    (item) => !item.roles || item.roles.some((role) => me.roles.includes(role))
  );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark">FR</div>
          <div><strong>File Review</strong><span>审查控制台</span></div>
        </div>
        <nav className="main-nav" aria-label="主导航">
          <p>工作区</p>
          {visibleNav.map((item) => (
            <button
              key={item.page}
              className={page === item.page ? "active" : ""}
              onClick={() => navigate(item.page)}
            >
              <span className="nav-mark">{item.mark}</span>
              {item.label}
              {item.page === "legal" && <i className="live-dot" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-note">
          <div className="lock-symbol">◇</div>
          <strong>私有边界已启用</strong>
          <p>租户 {me.tenant_id} · 默认仅本人可见</p>
        </div>
        <div className="user-block">
          <div className="avatar">{me.display_name.slice(0, 1)}</div>
          <div>
            <strong>{me.display_name}</strong>
            <span>{me.email}</span>
            <small>{me.roles.map((role) => roleLabels[role]).join(" / ")}</small>
          </div>
          <button onClick={logout} title="退出登录">↪</button>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div>
            <span className="topbar-breadcrumb">工作区 /</span>
            <strong>{navItems.find((item) => item.page === page)?.label}</strong>
          </div>
          <div className="topbar-meta">
            <span><i className="status-pip" /> 服务正常</span>
            <span>{new Date().toLocaleDateString("zh-CN", { year: "numeric", month: "long", day: "numeric" })}</span>
          </div>
        </header>
        <main className="content">
          <ErrorBanner error={error} />
          {page === "reviews" && !selectedReview && (
            <ReviewsPage onOpen={(id) => setSelectedReview(id)} />
          )}
          {page === "reviews" && selectedReview && (
            <ReviewDetail
              reviewId={selectedReview}
              me={me}
              onBack={() => setSelectedReview(null)}
              onTrace={openTrace}
              onChanged={() => undefined}
            />
          )}
          {page === "knowledge" && <KnowledgePage me={me} onTrace={openTrace} />}
          {page === "rules" && <RulesPage me={me} />}
          {page === "quality" && <QualityPage />}
          {page === "legal" && <LegalQueuePage onOpen={(id) => setSelectedReview(id)} />}
          {page === "approvals" && <ApprovalsPage onOpen={(id) => setSelectedReview(id)} />}
          {page === "traces" && <TraceExplorer initialQuery={traceQuery} nonce={traceNonce} onOpenReview={(id) => { setPage("reviews"); setSelectedReview(id); }} />}
          {page !== "reviews" && selectedReview && (
            <EmptyState title="无法同时打开多个上下文" text="请返回审查任务重新打开。" />
          )}
        </main>
      </div>
    </div>
  );
}
