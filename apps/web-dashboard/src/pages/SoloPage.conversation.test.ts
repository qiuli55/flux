import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const source = readFileSync(new URL("./SoloPage.tsx", import.meta.url), "utf8");

describe("Solo conversation creation", () => {
  it("keeps Flux Bot creation out of Solo", () => {
    expect(source).not.toContain("CreateBotDialog");
    expect(source).not.toContain("BotAvatar");
    expect(source).toContain("handleConversationCreated");
    expect(source).toContain("startNewConversation");
  });
});
