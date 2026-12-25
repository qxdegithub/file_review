import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ReviewsPage } from "../components/ReviewsPage";

describe("ReviewsPage 功能与边界校验", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        if (String(input) === "/api/reviews") {
          return Promise.resolve(
            new Response(JSON.stringify({ items: [], count: 0 }), {
              status: 200,
              headers: { "Content-Type": "application/json" }
            })
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      })
    );
  });

  it("空列表可打开上传表单，未选择文件时阻止提交并给出提示", async () => {
    const user = userEvent.setup();
    render(<ReviewsPage onOpen={vi.fn()} />);
    expect(await screen.findByText("还没有可查看的审查")).toBeInTheDocument();

    await user.click(screen.getAllByRole("button", { name: /新建/ })[0]);
    expect(screen.getByRole("heading", { name: "启动一次可追溯审查" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "＋ 添加字段" }));
    expect(screen.getByLabelText("字段名称")).toBeInTheDocument();
    await user.type(screen.getByLabelText("字段名称"), "合同编号");
    await user.type(screen.getByLabelText("字段标识"), "contract_no");

    await user.click(screen.getByRole("button", { name: /开始审查/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("请选择需要审查的文件");
    expect(screen.getByLabelText("字段标识")).toHaveValue("contract_no");
  });
});
