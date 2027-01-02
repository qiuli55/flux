// @vitest-environment jsdom
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { clearAuth, setAuth } from "../../api/auth";
import { api } from "../../api/client";
import { ComposerAttachmentMenu } from "./ComposerAttachmentMenu";

afterEach(() => { cleanup(); clearAuth(); vi.restoreAllMocks(); });

it("stops the IDE upload batch and drops old results if the profile changes", async () => {
  const signIn = (id: string) => setAuth({
    accessToken: id, refreshToken: "refresh-" + id, expiresAt: Date.now() + 600_000, user: { id, username: id },
  });
  signIn("first");
  const upload = vi.spyOn(api, "uploadAttachment").mockImplementation(async () => {
    signIn("second");
    return { id: "a", name: "first.txt", size: 1, mime: "text/plain" };
  });
  const onChange = vi.fn();
  const { container } = render(<ComposerAttachmentMenu attachments={[]} onChange={onChange} onOpenTools={() => {}} />);
  fireEvent.change(container.querySelector("input")!, { target: {
    files: [new File(["a"], "first.txt"), new File(["b"], "second.txt")],
  } });
  await waitFor(() => expect(container.textContent).toContain("添加附件"));
  expect(upload).toHaveBeenCalledTimes(1);
  expect(onChange).not.toHaveBeenCalled();
});
