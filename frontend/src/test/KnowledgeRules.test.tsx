import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { KnowledgePage } from "../components/KnowledgePage";
import { RulesPage } from "../components/RulesPage";
import type { KnowledgeItem, Me, RuleItem } from "../types";

const admin: Me = {
  user_id: "u-admin",
  email: "admin@demo.local",
  display_name: "Ada",
  tenant_id: "demo",
  roles: ["admin"],
  team: "governance"
};

const json = (value: unknown, status = 200) =>
  Promise.resolve(
    new Response(JSON.stringify(value), {
      status,
      headers: { "Content-Type": "application/json" }
    })
  );

describe("KnowledgePage 知识与发布功能", () => {
  it("管理员可看到草稿并显式发布，发布后状态和提示同步更新", async () => {
    const draft: KnowledgeItem = {
      id: "knowledge-1",
      title: "合同审核规范",
      kind: "policy",
      category: "规范/合同",
      tags: ["合同"],
      scope: "tenant",
      status: "draft",
      owner_id: admin.user_id,
      version: 1,
      filename: null,
      content: "合同应当包含违约责任。",
      markdown: "合同应当包含违约责任。",
      created_at: "2026-12-24T00:00:00Z",
      updated_at: "2026-12-24T00:00:00Z"
    };
    const published = { ...draft, status: "published" };
    const methods: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        methods.push(`${init?.method ?? "GET"} ${url}`);
        if (url.startsWith("/api/knowledge?") || url === "/api/knowledge") {
          return json({ items: [draft] });
        }
        if (url === "/api/knowledge/knowledge-1/publish" && init?.method === "POST") {
          return json(published);
        }
        return json({ detail: "not found" }, 404);
      })
    );
    const user = userEvent.setup();
    render(<KnowledgePage me={admin} onTrace={vi.fn()} />);

    expect(await screen.findByText("合同审核规范")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "确认发布" }));
    expect(await screen.findByRole("status")).toHaveTextContent("已发布到组织共享范围");
    expect(screen.getByText("已发布")).toBeInTheDocument();
    expect(methods).toContain("POST /api/knowledge/knowledge-1/publish");
  });
});

describe("RulesPage 规则编译和发布功能", () => {
  it("自然语言编译为确定性规则后，管理员可确认发布", async () => {
    const draft: RuleItem = {
      id: "rule-1",
      name: "禁止保证收益",
      category: "收益承诺",
      requirement: '合同禁止出现“保证收益”',
      compiled: { op: "forbidden_any", values: ["保证收益"] },
      kind: "deterministic",
      severity: "critical",
      points: 75,
      gate_required: true,
      scope: "tenant",
      status: "draft",
      version: 1,
      owner_id: admin.user_id,
      created_at: "2026-12-24T00:00:00Z",
      compile_explanation: "当文件出现禁止措辞时命中风险。"
    };
    const published: RuleItem = { ...draft, status: "published" };
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/rules") return json({ items: [] });
        if (url === "/api/rules/draft" && init?.method === "POST") {
          expect(JSON.parse(String(init.body))).toMatchObject({
            name: "禁止保证收益",
            requirement: '合同禁止出现“保证收益”',
            severity: "critical",
            gate_required: true
          });
          return json(draft, 201);
        }
        if (url === "/api/rules/rule-1/publish" && init?.method === "POST") {
          return json(published);
        }
        return json({ detail: "not found" }, 404);
      })
    );
    const user = userEvent.setup();
    render(<RulesPage me={admin} />);
    expect(await screen.findByText("暂无规则")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /编写要求/ }));
    await user.type(screen.getByLabelText("规则名称"), "禁止保证收益");
    await user.type(screen.getByLabelText("自然语言要求"), '合同禁止出现“保证收益”');
    await user.selectOptions(screen.getByLabelText("严重程度"), "critical");
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /编译为候选标准/ }));

    expect(await screen.findByText(/已编译为确定性规则/)).toBeInTheDocument();
    expect(screen.getByText("禁止保证收益")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "确认发布" }));
    await waitFor(() => {
      expect(screen.getByText(/已发布。新审查将固定使用此版本/)).toBeInTheDocument();
    });
  });
});
