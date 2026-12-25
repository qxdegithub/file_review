import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ReviewDetail } from "../components/ReviewDetail";
import type { Me, Review } from "../types";

const reviewer: Me = {
  user_id: "u-reviewer",
  email: "reviewer@demo.local",
  display_name: "Rita",
  tenant_id: "demo",
  roles: ["legal_reviewer"],
  team: "legal"
};

function reviewFixture(): Review {
  return {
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
      pack: "contract",
      summary: {
        score: 75,
        risk_level: "critical",
        requires_legal_review: true,
        gate_reasons: ["收益承诺风险"],
        finding_count: 1
      },
      extraction: { fields: [] },
      extraction_prompt: { mode: "heuristic", model: null },
      markdown: "# 审查",
      template: null,
      diff: [],
      policy_hits: [],
      rule_results: [],
      review_items: [],
      findings: [
        {
          id: "finding-1",
          rule_id: "rule-1",
          rule_name: "禁止保证收益",
          category: "收益承诺",
          severity: "critical",
          points: 75,
          status: "active",
          gate_required: true,
          explanation: "发现保证收益",
          evidence: [{ quote: "保证收益" }],
          basis: [],
          suggestion: {
            summary: "删除保证收益",
            recommended_wording: "建议删除保证收益承诺。",
            basis: [],
            status: "proposed"
          }
        }
      ],
      risk: { score: 75, level: "critical", category_scores: { 收益承诺: 75 } },
      gate_reasons: ["收益承诺风险"],
      resolutions: {},
      trace_id: "trace-1"
    }
  };
}

describe("ReviewDetail 法务交互", () => {
  beforeEach(() => {
    const initial = reviewFixture();
    const resolved = reviewFixture();
    resolved.score = 0;
    resolved.risk_level = "low";
    resolved.result.risk = { score: 0, level: "low", category_scores: {} };
    resolved.result.findings[0].status = "false_positive";
    resolved.result.resolutions = { "finding-1": { resolution: "false_positive" } };

    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/reviews/review-1" && (!init?.method || init.method === "GET")) {
          return Promise.resolve(
            new Response(JSON.stringify(initial), {
              status: 200,
              headers: { "Content-Type": "application/json" }
            })
          );
        }
        if (url.endsWith("/resolution") && init?.method === "POST") {
          expect(JSON.parse(String(init.body))).toEqual({
            resolution: "false_positive",
            reason: "原文并非真实承诺"
          });
          return Promise.resolve(
            new Response(JSON.stringify(resolved), {
              status: 200,
              headers: { "Content-Type": "application/json" }
            })
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      })
    );
  });

  it("审核员填写理由后可标记误报，页面刷新分数和结果而非覆盖原件", async () => {
    const user = userEvent.setup();
    render(
      <ReviewDetail
        reviewId="review-1"
        me={reviewer}
        onBack={vi.fn()}
        onTrace={vi.fn()}
        onChanged={vi.fn()}
      />
    );
    expect(await screen.findByRole("heading", { name: "高风险合同" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /风险与建议/ }));
    await user.type(screen.getByPlaceholderText(/填写确认或误报理由/), "原文并非真实承诺");
    await user.click(screen.getByRole("button", { name: "标记误报" }));

    await waitFor(() => {
      expect(screen.getByRole("status")).toBeInTheDocument();
    });
    expect(screen.getByText("已标记为误报，并从当前有效分数中排除。")).toBeInTheDocument();
    expect(screen.getAllByText("已标记误报").length).toBeGreaterThan(0);
  });

  it("未填写理由时不发送误报请求", async () => {
    const user = userEvent.setup();
    render(
      <ReviewDetail
        reviewId="review-1"
        me={reviewer}
        onBack={vi.fn()}
        onTrace={vi.fn()}
        onChanged={vi.fn()}
      />
    );
    await screen.findByRole("heading", { name: "高风险合同" });
    await user.click(screen.getByRole("button", { name: /风险与建议/ }));
    await user.click(screen.getByRole("button", { name: "标记误报" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("确认或标记误报前请填写审核理由");
  });
});
