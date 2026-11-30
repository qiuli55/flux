// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import { ExplorerContextMenu } from "./ExplorerContextMenu";

vi.mock("../../api/client", () => ({
  api: {
    createWorkspaceFile: vi.fn(),
    createWorkspaceDirectory: vi.fn(),
    renameWorkspacePath: vi.fn(),
    deleteWorkspacePath: vi.fn(),
  },
}));
vi.mock("../../app/toast", () => ({ toast: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function fixture() {
  render(
    <>
      <div
        className="view-ide"
        data-project-id="project-1"
        data-workspace-root="/workspace"
      >
        <ul>
          <li className="t-root">
            <div className="t-row" tabIndex={0}>
              <span className="t-name">workspace</span>
            </div>
            <ul>
              <li>
                <div className="t-row is-file" tabIndex={0}>
                  <span className="t-name">readme.md</span>
                </div>
              </li>
            </ul>
          </li>
        </ul>
      </div>
      <ExplorerContextMenu />
    </>,
  );
  return screen.getByText("readme.md").parentElement!;
}

it("supports a keyboard context menu, arrow navigation and Escape focus return", async () => {
  const row = fixture();
  row.focus();
  fireEvent.keyDown(row, { key: "F10", shiftKey: true });
  const menu = await screen.findByRole("menu", { name: "文件操作" });
  expect(document.activeElement).toBe(
    screen.getByRole("menuitem", { name: "打开" }),
  );
  fireEvent.keyDown(menu, { key: "End" });
  expect(document.activeElement).toBe(
    screen.getByRole("menuitem", { name: "复制绝对路径" }),
  );
  fireEvent.keyDown(menu, { key: "Escape" });
  expect(screen.queryByRole("menu")).toBeNull();
  expect(document.activeElement).toBe(row);
});

it("keeps a failed file form open and retries without losing the entered name", async () => {
  const row = fixture();
  vi.mocked(api.createWorkspaceFile)
    .mockRejectedValueOnce(new Error("Permission denied"))
    .mockResolvedValueOnce({ path: "notes.md" });
  fireEvent.contextMenu(row, { clientX: 40, clientY: 60 });
  fireEvent.click(await screen.findByRole("menuitem", { name: "新建文件" }));
  const field = await screen.findByRole("textbox", { name: /名称/ });
  fireEvent.change(field, { target: { value: "notes.md" } });
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "Permission denied",
  );
  expect(field).toHaveProperty("value", "notes.md");
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(api.createWorkspaceFile).toHaveBeenLastCalledWith(
    "project-1",
    "notes.md",
  );
});

it("requires explicit confirmation before deleting a file", async () => {
  const row = fixture();
  vi.mocked(api.deleteWorkspacePath).mockResolvedValue({ path: "readme.md" });
  fireEvent.contextMenu(row);
  fireEvent.click(await screen.findByRole("menuitem", { name: "删除" }));
  await screen.findByRole("dialog", { name: "删除" });
  expect(api.deleteWorkspacePath).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(api.deleteWorkspacePath).toHaveBeenCalledOnce();
  expect(api.deleteWorkspacePath).toHaveBeenCalledWith(
    "project-1",
    "readme.md",
  );
});
