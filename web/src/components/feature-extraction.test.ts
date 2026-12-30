import { describe, expect, it } from "vitest";

import { splitCompactionContent, COMPACTION_END_MARKER, COMPACTION_PREFIXES } from "./sessions/session-utils";
import { formatBytes, formatDuration, backupFileName } from "./system/system-utils";
import { prettyCategory, trustVisual, verdictVisual } from "./skills/skill-visuals";

describe("extracted feature helpers", () => {
  it("splits compaction markers from normal session content", () => {
    expect(splitCompactionContent("plain text")).toBeNull();
    const split = splitCompactionContent(
      COMPACTION_PREFIXES[0] + "\ncompacted body\n" + COMPACTION_END_MARKER + "\ntail"
    );
    expect(split).not.toBeNull();
    expect(split?.remainder).toContain("tail");
  });

  it("formats bytes and durations for the System page", () => {
    expect(formatBytes(1024)).toContain("KB");
    expect(formatDuration(3661)).toContain("h");
    expect(backupFileName("/tmp/alice-backup-2026.tar.gz")).toBe("alice-backup-2026.tar.gz");
  });

  it("normalizes skill categories and trust/verdict visuals", () => {
    expect(prettyCategory("social-media", "social_media")).toBeTruthy();
    expect(trustVisual("official")).toBeTruthy();
    expect(verdictVisual("safe")).toBeTruthy();
  });
});
