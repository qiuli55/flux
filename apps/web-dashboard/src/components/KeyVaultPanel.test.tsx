// @vitest-environment jsdom
/**
 * 密钥库面板竞态测试：探测在途时切表单 / 关弹层，旧结果不得写回新表单。
 *
 * 只模拟 API（Promise 门闩控制放行时机），不发真实网络。
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ApiKeyEntry, KeyProbeResult } from "../api/types";

const h = vi.hoisted(() => ({
  listApiKeys: vi.fn(),
  createApiKey: vi.fn(),
  updateApiKey: vi.fn(),
  deleteApiKey: vi.fn(),
  probeApiKey: vi.fn(),
  notifyModelCatalogChanged: vi.fn(),
}));

vi.mock("../api/client", () => ({
  api: {
    listApiKeys: h.listApiKeys,
    createApiKey: h.createApiKey,
    updateApiKey: h.updateApiKey,
    deleteApiKey: h.deleteApiKey,
    probeApiKey: h.probeApiKey,
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock("../utils/modelCatalog", () => ({
  notifyModelCatalogChanged: h.notifyModelCatalogChanged,
}));

import { KeyVaultPanel } from "./KeyVaultPanel";

function entry(id: string, name: string, models: string[]): ApiKeyEntry {
  return {
    id,
    name,
    provider: "deepseek",
    base_url: "https://api.deepseek.com",
    wire_api: "",
    models,
    key_hint: "••••5678",
    enabled: true,
    model_connectivity: {},
    created_at: null,
    updated_at: null,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const UNREACHABLE_A: KeyProbeResult = {
  ok: false,
  skipped: false,
  models: [
    {
      model: "model-a",
      ok: false,
      status: "unreachable",
      reason_code: "model_unavailable",
      reason: "模型 A 不可用",
    },
  ],
};

async function openEditAndProbe(index: number) {
  const editButtons = await screen.findAllByRole("button", { name: "编辑" });
  fireEvent.click(editButtons[index]!);
  fireEvent.click(screen.getByRole("button", { name: "重新检查" }));
  await waitFor(() => expect(h.probeApiKey).toHaveBeenCalled());
}

beforeEach(() => {
  vi.clearAllMocks();
  h.listApiKeys.mockResolvedValue([
    entry("a", "密钥 A", ["model-a"]),
    entry("b", "密钥 B", ["model-b"]),
  ]);
});

afterEach(() => cleanup());

describe("KeyVaultPanel probe race", () => {
  it("切到「添加密钥」后丢弃旧探测结果", async () => {
    const gate = deferred<KeyProbeResult>();
    h.probeApiKey.mockReturnValue(gate.promise);

    render(<KeyVaultPanel />);
    await screen.findByText(/密钥 A/);
    await openEditAndProbe(0);
    expect(h.probeApiKey).toHaveBeenLastCalledWith("a");

    // 探测仍挂起时打开新建表单
    fireEvent.click(screen.getByRole("button", { name: "添加密钥" }));
    expect((document.getElementById("key-name") as HTMLInputElement).value).toBe("");

    await act(async () => {
      gate.resolve(UNREACHABLE_A);
      await gate.promise;
    });
    await waitFor(() => expect(h.listApiKeys).toHaveBeenCalledTimes(2));

    // 新表单仍是 idle：没有 A 的探测面板或模型结果
    expect(screen.queryByText("连通性检查")).toBeNull();
    expect(screen.queryByText("模型 A 不可用")).toBeNull();
    expect((document.getElementById("key-name") as HTMLInputElement).value).toBe("");
  });

  it("关闭弹层后打开另一条编辑，旧请求返回不写回", async () => {
    const gate = deferred<KeyProbeResult>();
    h.probeApiKey.mockReturnValue(gate.promise);

    render(<KeyVaultPanel />);
    await screen.findByText(/密钥 A/);
    await openEditAndProbe(0);

    const foot = document.querySelector(".fx-modal-foot") as HTMLElement;
    fireEvent.click(within(foot).getByRole("button", { name: "关闭" }));

    const editButtons = screen.getAllByRole("button", { name: "编辑" });
    fireEvent.click(editButtons[1]!);
    expect((document.getElementById("key-name") as HTMLInputElement).value).toBe("密钥 B");

    await act(async () => {
      gate.resolve(UNREACHABLE_A);
      await gate.promise;
    });
    await waitFor(() => expect(h.listApiKeys).toHaveBeenCalledTimes(2));

    expect(screen.queryByText("连通性检查")).toBeNull();
    expect(screen.queryByText("模型 A 不可用")).toBeNull();
    expect((document.getElementById("key-name") as HTMLInputElement).value).toBe("密钥 B");
  });

  it("保存返回时若已切到新表单，不接管表单也不发起探测", async () => {
    const gate = deferred<ApiKeyEntry>();
    h.createApiKey.mockReturnValue(gate.promise);

    render(<KeyVaultPanel />);
    await screen.findByText(/密钥 A/);

    fireEvent.click(screen.getByRole("button", { name: "添加密钥" }));
    fireEvent.change(document.getElementById("key-name")!, { target: { value: "临时密钥" } });
    fireEvent.change(document.getElementById("key-models")!, { target: { value: "model-x" } });
    fireEvent.change(document.getElementById("key-api-key")!, {
      target: { value: "sk-test-not-a-real-key" },
    });
    fireEvent.click(screen.getByRole("button", { name: "创建并检查" }));
    await waitFor(() => expect(h.createApiKey).toHaveBeenCalledTimes(1));

    // 保存仍挂起时再次点「添加密钥」：切到一张新的空表单
    fireEvent.click(screen.getByRole("button", { name: "添加密钥" }));

    await act(async () => {
      gate.resolve(entry("new", "刚保存的密钥", ["model-x"]));
      await gate.promise;
    });

    // 旧保存不得把新表单切进编辑态，也不得开始探测
    expect((document.getElementById("key-name") as HTMLInputElement).value).toBe("");
    expect(screen.queryByText("刚保存的密钥")).toBeNull();
    expect(h.probeApiKey).not.toHaveBeenCalled();
  });

  it("保存已成功但表单已关闭时仍刷新列表并广播目录", async () => {
    const gate = deferred<ApiKeyEntry>();
    h.createApiKey.mockReturnValue(gate.promise);
    h.listApiKeys
      .mockResolvedValueOnce([entry("a", "密钥 A", ["model-a"])])
      .mockResolvedValue([
        entry("a", "密钥 A", ["model-a"]),
        entry("new", "刚保存的密钥", ["model-x"]),
      ]);

    render(<KeyVaultPanel />);
    await screen.findByText(/密钥 A/);

    fireEvent.click(screen.getByRole("button", { name: "添加密钥" }));
    fireEvent.change(document.getElementById("key-name")!, { target: { value: "临时密钥" } });
    fireEvent.change(document.getElementById("key-models")!, { target: { value: "model-x" } });
    fireEvent.change(document.getElementById("key-api-key")!, {
      target: { value: "sk-test-not-a-real-key" },
    });
    fireEvent.click(screen.getByRole("button", { name: "创建并检查" }));
    await waitFor(() => expect(h.createApiKey).toHaveBeenCalledTimes(1));

    // 保存仍挂起时关闭弹层（表单代数已变）
    const foot = document.querySelector(".fx-modal-foot") as HTMLElement;
    fireEvent.click(within(foot).getByRole("button", { name: "取消" }));

    await act(async () => {
      gate.resolve(entry("new", "刚保存的密钥", ["model-x"]));
      await gate.promise;
    });

    // 列表已刷新出新 key，且广播了目录变更；没有发起探测、没有重新打开旧表单。
    await screen.findByText(/刚保存的密钥/);
    await waitFor(() => expect(h.listApiKeys).toHaveBeenCalledTimes(2));
    expect(h.notifyModelCatalogChanged).toHaveBeenCalled();
    expect(h.probeApiKey).not.toHaveBeenCalled();
  });

  it("启用/停用成功后广播模型目录变更", async () => {
    h.listApiKeys.mockResolvedValue([entry("a", "密钥 A", ["model-a"])]);
    h.updateApiKey.mockResolvedValue(entry("a", "密钥 A", ["model-a"]));

    render(<KeyVaultPanel />);
    await screen.findByText(/密钥 A/);

    const toggle = document.querySelector(".fx-switch") as HTMLButtonElement;
    fireEvent.click(toggle);

    await waitFor(() => expect(h.updateApiKey).toHaveBeenCalledWith("a", { enabled: false }));
    expect(h.notifyModelCatalogChanged).toHaveBeenCalled();
  });
});
