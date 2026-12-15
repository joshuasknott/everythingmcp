// A local, deterministic conversation. No prompt, email or credential leaves this page.
const demo = document.querySelector("#walkthrough");
const find = selector => demo.querySelector(selector);
const scenes = [...demo.querySelectorAll(".scene")];
const title = find("#scene-title");
const app = find("#story-app");
const reset = find(".reset");
const review = find("#review");
const delegate = find("#delegate");
const jobs = [...demo.querySelectorAll("#jobs article")];
const progress = find("#progress");
const compare = find("#compare");
const jobStatus = find("#job-status");
const draftStatus = find("#draft-status");
const replay = find("#replay");
const announcements = find("#scene-updates");
const results = [
  "The saved-card flow reuses an expired payment session in shop/web.",
  "The browser got a 409 with a saved card and a 201 with a new one on shop.example.test."
];
const pending = jobs.map(job => job.querySelector("p").textContent);

const references = find("#references");
const reports = [...demo.querySelectorAll("[data-report]")].map((source, index) => {
  const [customer, account] = source.querySelectorAll("b");
  const label = document.createElement("label");
  const check = document.createElement("input");
  check.type = "checkbox";
  check.checked = true;
  const details = document.createElement("span");
  const icon = source.querySelector("img");
  const name = source.querySelector("strong").textContent;
  const identity = document.createElement("strong");
  identity.textContent = icon.alt + " · " + name;
  details.append(identity, " ", source.querySelector("q").cloneNode(true));
  label.append(check, details);
  find(".excerpts").append(label);
  const subject = source.querySelector("summary span").textContent;
  const reference = document.createElement("li");
  const profile = document.createElement("strong");
  profile.textContent = icon.alt + " · " + source.dataset.profile;
  const link = document.createElement("small");
  link.textContent = "https://mail.example.test/" + source.dataset.report + "/report-7";
  reference.append(profile, subject, link);
  references.querySelector("ul").append(reference);
  return {
    customer: customer.textContent, account: account.textContent,
    subject, check, icon, reference,
    opening: [
      "Thanks for flagging the expired session on mobile.",
      "Thanks for testing a new card and sharing what worked.",
      "Thanks for sending the 409 error from the bookshop."
    ][index]
  };
});

let selected = [];
let activeDraft;
let extraFinding;
const decisions = new Map();

function reviewer() {
  return app.value === "claude" ? "Codex" : "Claude";
}

function setHost(id) {
  const owner = id === "approve";
  const peerIcon = "/assets/" + reviewer().toLowerCase() + ".svg";
  title.querySelector("img").src = "/assets/" + (owner ? "brand" : app.value) + ".svg";
  title.querySelector("span").textContent = owner ? "Hitch" : app.selectedOptions[0].text;
  find(".finding img").src = document.querySelector(".adapter .agent").src = peerIcon;
  find(".finding strong").textContent = reviewer();
  // The app is chosen before any handoff. A real client's grant never follows
  // another app into the middle of a request.
  app.hidden = id !== "search";
}

app.addEventListener("change", () => {
  setHost("search");
  announcements.textContent = app.selectedOptions[0].text + " will ask " + reviewer() + " to review.";
});
setHost("search");

function show(id, message) {
  setHost(id);
  for (const scene of scenes) scene.hidden = scene.id !== id;
  title.focus({preventScroll: true});
  const {top, bottom} = demo.getBoundingClientRect();
  if (top < 0 || bottom > innerHeight) demo.scrollIntoView({block: "start"});
  announcements.textContent = message;
}

function updateSelection() {
  selected = reports.filter(report => report.check.checked);
  for (const report of reports) report.reference.hidden = !report.check.checked;
  delegate.disabled = !selected.length;
  delegate.textContent = selected.length
    ? "Share " + selected.length + (selected.length === 1 ? " excerpt" : " excerpts")
    : "Select an excerpt";
}

function restart() {
  decisions.clear();
  references.open = false;
  for (const report of reports) report.check.checked = true;
  for (const source of demo.querySelectorAll(".sources details")) source.open = false;
  show("search", "Example restarted. Three reports found.");
}

function updateJobs() {
  const active = jobs.filter(job => job.dataset.status === "running").length;
  const complete = jobs.filter(job => job.dataset.status === "complete").length;
  progress.hidden = !active;
  compare.hidden = !complete;
  compare.textContent = "Ask " + reviewer() + (complete === 2 ? " to compare" : " to review");
  if (active) {
    jobStatus.textContent = active === 2 ? "Two agents running." : "One agent running.";
  } else if (complete) {
    jobStatus.textContent = (complete === 2 ? "Share both findings with " : "Only the finished result goes to ") + reviewer() + ".";
  } else {
    jobStatus.textContent = "Both stopped. Restart an agent to continue.";
  }
  announcements.textContent = jobStatus.textContent;
}

function setJob(index, status) {
  const job = jobs[index];
  const control = job.querySelector("button");
  const name = job.querySelector("h3").textContent;
  job.dataset.status = status;
  job.querySelector("p").textContent = {
    running: pending[index],
    stopped: "Stopped. No finding to share.",
    complete: results[index]
  }[status];
  control.textContent = (status === "running" ? "Stop " : "Restart ") + name;
  control.hidden = status === "complete";
}

function listDrafts() {
  const list = find("#draft-list");
  list.replaceChildren();
  for (const report of selected) {
    const row = document.createElement("div");
    const from = document.createElement("strong");
    from.textContent = report.account;
    const decision = decisions.get(report);
    const action = document.createElement(decision ? "span" : "button");
    if (decision) {
      action.textContent = decision;
    } else {
      action.className = "text-button";
      action.type = "button";
      action.textContent = "Review draft";
      action.setAttribute("aria-label", "Review draft from " + report.account);
      action.addEventListener("click", () => openProposal(report));
    }
    row.append(report.icon.cloneNode(), from, action);
    list.append(row);
  }
  const remaining = selected.length - decisions.size;
  draftStatus.textContent = remaining
    ? remaining + (remaining === 1 ? " draft awaits review." : " drafts await review.")
    : "Review complete. No real email sent.";
  replay.hidden = Boolean(remaining);
}

function openProposal(report) {
  activeDraft = report;
  find("#sender").textContent = report.account;
  find("#recipient").textContent = report.customer;
  find("#subject").textContent = "Re: " + report.subject;
  find("#message").textContent = report.opening + " " + extraFinding +
    " We’ll follow up here when a fix is ready.";
  show("approve", "Review a sample reply from " + report.account);
}

function decide(outcome) {
  decisions.set(activeDraft, outcome);
  listDrafts();
  show("draft", outcome + " for " + activeDraft.account + ". " + draftStatus.textContent);
}

document.querySelector("#try-demo").addEventListener("click", event => {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (find("#search").hidden) return show(scenes.find(scene => !scene.hidden).id, "Continuing the demo.");
  const source = find("[data-report]");
  source.open = true;
  source.querySelector("summary").focus({preventScroll: true});
  demo.scrollIntoView({block: "nearest"});
});

review.addEventListener("click", () => {
  updateSelection();
  show("share", "Choose which excerpts to share with Devin and Antigravity.");
});
find(".excerpts").addEventListener("change", updateSelection);
delegate.addEventListener("click", () => {
  if (!selected.length) return;
  find("#sent-prompt").textContent = selected.length === 1
    ? "Use just that excerpt and issue #418. Test on the staging site only."
    : "Use those " + selected.length + " excerpts and issue #418. Test on the staging site only.";
  jobs.forEach((_, index) => setJob(index, "running"));
  updateJobs();
  show("investigate", jobStatus.textContent);
});
jobs.forEach((job, index) => {
  job.querySelector("button").addEventListener("click", () => {
    setJob(index, job.dataset.status === "running" ? "stopped" : "running");
    updateJobs();
  });
});
progress.addEventListener("click", () => {
  jobs.forEach((job, index) => {
    if (job.dataset.status === "running") setJob(index, "complete");
    job.querySelector("button").hidden = true;
  });
  updateJobs();
  compare.focus();
});
compare.addEventListener("click", () => {
  const code = jobs[0].dataset.status === "complete";
  const browser = jobs[1].dataset.status === "complete";
  find("#finding").textContent = code && browser
    ? "The test confirms the code finding. Checkout needs to refresh the payment session before charging a saved card."
    : code ? "The code points to an expired session. We still need a browser test."
      : "The saved-card test failed. We still need to check the code.";
  extraFinding = browser ? "We’ve reproduced the saved-card issue. A new card worked in our test." : "We’re investigating an issue with saved cards.";
  listDrafts();
  show("draft", reviewer() + " reviewed the findings. " + draftStatus.textContent);
});
for (const back of demo.querySelectorAll("[data-back]")) {
  back.addEventListener("click", () => show(back.dataset.back, "Returned to " + (back.dataset.back === "draft" ? "drafts." : "reports.")));
}
find("#accept").addEventListener("click", () => decide("Approved in demo"));
find("#reject").addEventListener("click", () => decide("Rejected"));
reset.addEventListener("click", restart);
replay.addEventListener("click", restart);
reset.hidden = false;
review.hidden = false;
