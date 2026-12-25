import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApprovalsPage, LegalQueuePage } from "../components/Queues";
import { TraceExplorer } from "../components/TraceExplorer";
import type { Review, TraceGroup } from "../types";

const json = (value: unknown, status = 200) =>
  Promise.resolve(
    new Response(JSON.stringify(value), {
      status,
      headers: { "Content-Type": "application/json" }
    })
  );

const review = {
  id: "review-1",
  title: "高风险合同",
  pack: "contract",
  status: "legal_review",
  score: 75,
  risk_level: "critical",
  requires_legal_review: true,
  document_id: "doc-1",
  owner_id: "u-alice",
  trace_id: "trace-1",
  created_at: "2026-12-24T00:00:00Z",
  updated_at: "2026-12-24T00:00:00Z",
  manifest: {},
  result: {
    summary: {
      score: 75,
      risk_level: "critical",
      requires_legal_review: true,
      gate_reasons: ["风险等级为 critical"],
      finding_count: 1
    },
    gate_reasons: ["风险等级为 critical"],
    legal_review: null
  }
} as unknown as Review;

describe("法务与审批队列功能", () => {
  it("法务待办显示风险摘要并打开关联审查", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        if (String(input) === "/api/legal/tasks") return json({ items: [review] });
        return json({ detail: "not found" }, 404);
      })
    );
    const onOpen = vi.fn();
    const user = userEvent.setup();
    render(<LegalQueuePage onOpen={onOpen} />);
    expect(await screen.findByText("高风险合同")).toBeInTheDocument();
    expect(screen.getByText(/风险等级为 critical/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /高风险合同/ }));
    expect(onOpen).toHaveBeenCalledWith("review-1");
  });

  it("审批人批准后任务移出队列并显示成功提示", async () => {
    const methods: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        methods.push(`${init?.method ?? "GET"} ${url}`);
        if (url === "/api/approvals") {
          return json({
            items: [
              {
                id: "approval-1",
                status: "pending",
                created_at: "2026-12-24T00:00:00Z",
                review
              }
            ]
          });
        }
        if (url === "/api/approvals/approval-1/decision" && init?.method === "POST") {
          expect(JSON.parse(String(init.body))).toEqual({ decision: "approved", reason: "" });
          return json({ id: "approval-1", status: "completed", decision: "approved" });
        }
        return json({ detail: "not found" }, 404);
      })
    );
    const user = userEvent.setup();
    render(<ApprovalsPage onOpen={vi.fn()} />);
    expect(await screen.findByText("高风险合同")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "批准" }));
    expect(await screen.findByText(/审批决定已记录/)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("审批队列已清空")).toBeInTheDocument();
    });
    expect(methods).toContain("POST /api/approvals/approval-1/decision");
  });
});

describe("Trace Explorer 查询与检查功能", () => {
  it("按 Trace ID 展示瀑布、筛选阶段并打开 Span 结构化属性", async () => {
    const trace: TraceGroup = {
      trace_id: "trace-1",
      resource_type: "review",
      resource_id: "review-1",
      review_id: "review-1",
      status: "ok",
      root_name: "文件智能审查",
      started_at: "2026-12-24T00:00:00Z",
      duration_ms: 18,
      span_count: 2,
      spans: [
        {
          id: "span-row-1",
          span_id: "root-span",
          parent_span_id: null,
          kind: "workflow.root",
          name: "文件智能审查",
          status: "ok",
          started_at: "2026-12-24T00:00:00Z",
          ended_at: "2026-12-24T00:00:00Z",
          duration_ms: 18,
          attributes: { pack: "contract" },
          error: null,
          resource_type: "review",
          resource_id: "review-1",
          review_id: "review-1"
        },
        {
          id: "span-row-2",
          span_id: "risk-span",
          parent_span_id: "root-span",
          kind: "decision.risk",
          name: "风险计分与人工分流",
          status: "ok",
          started_at: "2026-12-24T00:00:00Z",
          ended_at: "2026-12-24T00:00:00Z",
          duration_ms: 2.5,
          attributes: { score: 75, level: "critical" },
          error: null,
          resource_type: "review",
          resource_id: "review-1",
          review_id: "review-1"
        }
      ]
    };
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        requests.push(url);
        if (url.startsWith("/api/traces?")) return json({ items: [trace] });
        return json({ detail: "not found" }, 404);
      })
    );
    const onOpenReview = vi.fn();
    const user = userEvent.setup();
    render(
      <TraceExplorer
        initialQuery={{ trace_id: "trace-1" }}
        nonce={1}
        onOpenReview={onOpenReview}
      />
    );

    expect((await screen.findAllByText("风险计分与人工分流")).length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: /风险计分与人工分流/ }));
    expect(screen.getByText(/"score": 75/)).toBeInTheDocument();
    expect(requests[0]).toContain("trace_id=trace-1");
    await user.click(screen.getByRole("button", { name: /打开关联审查/ }));
    expect(onOpenReview).toHaveBeenCalledWith("review-1");
  });
});
