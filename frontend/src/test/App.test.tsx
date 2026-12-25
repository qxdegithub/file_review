import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

const jsonResponse = (body: unknown, status = 200) =>
  Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" }
    })
  );

const demoAccounts = {
  password: "demo-password",
  items: [
    {
      email: "alice@demo.local",
      display_name: "Alice · 业务上传人",
      tenant: "demo",
      role: "user"
    },
    {
      email: "reviewer@demo.local",
      display_name: "Rita · 法务审核员",
      tenant: "demo",
      role: "legal_reviewer"
    }
  ]
};

const alice = {
  user_id: "u-alice",
  email: "alice@demo.local",
  display_name: "Alice · 业务上传人",
  tenant_id: "demo",
  roles: ["user"],
  team: "demo"
};

describe("React Console 登录与核心导航功能", () => {
  beforeEach(() => localStorage.clear());

  it("展示演示身份，登录成功后进入仅含授权角色的工作台", async () => {
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        requests.push(`${init?.method ?? "GET"} ${url}`);
        if (url === "/api/auth/demo-accounts") return jsonResponse(demoAccounts);
        if (url === "/api/auth/login") {
          return jsonResponse({ access_token: "test-token", token_type: "bearer" });
        }
        if (url === "/api/auth/me") return jsonResponse(alice);
        if (url === "/api/reviews") return jsonResponse({ items: [], count: 0 });
        return jsonResponse({ detail: "not found" }, 404);
      })
    );
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByRole("heading", { name: "登录工作台" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Alice/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Rita/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /进入审查台/ }));

    expect(await screen.findByRole("heading", { name: "审查任务" })).toBeInTheDocument();
    expect(screen.getByText("Alice · 业务上传人")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /知识库/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /法务复核/ })).not.toBeInTheDocument();
    expect(requests).toContain("POST /api/auth/login");
    expect(localStorage.getItem("file-review-token")).toBe("test-token");
  });

  it("认证失败时显示服务端错误且不写入登录状态", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/auth/demo-accounts") return jsonResponse(demoAccounts);
        if (url === "/api/auth/login") {
          return jsonResponse({ detail: "邮箱或密码错误" }, 401);
        }
        return jsonResponse({ detail: "not found" }, 404);
      })
    );
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /进入审查台/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("邮箱或密码错误");
    expect(localStorage.getItem("file-review-token")).toBeNull();
    expect(screen.getByRole("heading", { name: "登录工作台" })).toBeInTheDocument();
  });
});
