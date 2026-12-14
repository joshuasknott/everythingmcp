// Illustrative identities and crisp launch copy aligned with Track A Accounts & Switchboard.

export const openerWords = [
  { word: "Work.", icon: "gmail", tone: "navy" as const },
  { word: "Personal.", icon: "gmail", tone: "ok" as const },
  { word: "Client.", icon: "outlook", tone: "warn" as const },
  { word: "Side project.", icon: "github", tone: "cobalt" as const },
] as const;

export const hookAccounts = [
  {
    id: "gmail",
    name: "Gmail",
    account: "alex@acme.co",
    label: "Work",
    stripes: ["#ff4a40", "#3484f6", "#04a867", "#ffbd03"],
    tone: "navy" as const,
  },
  {
    id: "gmail",
    name: "Gmail",
    account: "alex@gmail.com",
    label: "Personal",
    stripes: ["#ff4a40", "#3484f6", "#04a867", "#ffbd03"],
    tone: "ok" as const,
  },
  {
    id: "outlook",
    name: "Outlook",
    account: "alex@north.co",
    label: "Client",
    stripes: ["#12a7ee"],
    tone: "warn" as const,
  },
  {
    id: "github",
    name: "GitHub",
    account: "@acme-alex",
    label: "Studio",
    stripes: ["#101010"],
    tone: "navy" as const,
  },
  {
    id: "github",
    name: "GitHub",
    account: "@alexchen",
    label: "Personal",
    stripes: ["#101010"],
    tone: "cobalt" as const,
  },
] as const;

export const proofPrompt =
  "Friday deadlines across Work + Client Gmail, and Studio PRs.";

export const proofSources = [
  {
    id: "gmail",
    name: "Gmail",
    account: "alex@acme.co",
    label: "Work",
    tone: "navy" as const,
  },
  {
    id: "gmail",
    name: "Gmail",
    account: "alex.client@gmail.com",
    label: "Client",
    tone: "warn" as const,
  },
  {
    id: "github",
    name: "GitHub",
    account: "@acme-alex",
    label: "Studio",
    tone: "cobalt" as const,
  },
] as const;

export const proofAnswers = [
  {
    before: "Launch cut-off: ",
    focus: "Friday 5pm",
    after: "",
    sourceLabel: "Work Gmail",
    sourceIcon: "gmail",
    sourceTone: "navy" as const,
  },
  {
    before: "Client sign-off: ",
    focus: "Thursday noon",
    after: "",
    sourceLabel: "Client Gmail",
    sourceIcon: "gmail",
    sourceTone: "warn" as const,
  },
  {
    before: "",
    focus: "PR #142",
    after: " ready for review",
    sourceLabel: "Studio GitHub",
    sourceIcon: "github",
    sourceTone: "cobalt" as const,
  },
] as const;

export const harnesses = [
  ["codex", "Codex"],
  ["claude", "Claude Code"],
  ["cursor", "Cursor"],
  ["devin", "Devin"],
  ["antigravity", "Antigravity"],
] as const;

export const switchboardAccounts = [
  {
    id: "gmail",
    name: "Gmail",
    account: "alex@acme.co",
    label: "Work",
    defaultShared: true,
    tone: "navy" as const,
  },
  {
    id: "gmail",
    name: "Gmail",
    account: "alex@gmail.com",
    label: "Personal",
    defaultShared: true,
    tone: "warn" as const,
  },
  {
    id: "github",
    name: "GitHub",
    account: "@acme-alex",
    label: "Studio",
    defaultShared: true,
    tone: "cobalt" as const,
  },
] as const;
