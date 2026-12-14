const resources = [...document.querySelectorAll("#resources input[value]")];
const bridge = document.querySelector("#grant-bridge");
const resourceSummary = document.querySelector("#shared-resources");
const harness = document.querySelector("#harness");
const harnessIcon = document.querySelector("#harness-icon");
const accounts = [...document.querySelectorAll("#account-choices input")];
const operations = [...document.querySelectorAll("#operations input")];
const heading = document.querySelector("#grant-heading");
const shared = document.querySelector("#shared");
const query = document.querySelector("#sample-query");
const samples = [
  ["gmail-work", "Friday release checklist", "The team needs your sign-off by 3 pm."],
  ["gmail-personal", "Dinner on Friday", "Our table is booked for seven."],
  ["outlook-consulting", "Client review", "Please bring the new cost estimate."],
  ["github-studio", "Review retry logic", "The new tests cover the offline state."],
  ["gcalendar-work", "Friday planning", "The planning call starts at 10 am."],
  ["gdrive-work", "Quarterly plan", "The launch window has moved to September."]
];

function simulate() {
  const grant = grants[harness.value];
  const results = document.querySelector("#sample-results");
  const status = document.querySelector("#sample-status");
  const search = grant.operations.includes("search");
  const read = grant.operations.includes("read");
  document.querySelector("#simulation").hidden = false;
  results.replaceChildren();
  query.disabled = !search || !grant.accounts.length;
  if (query.disabled) {
    status.textContent = read && grant.accounts.length
      ? "Read is enabled. The tool needs an exact item ID because search is off."
      : "Select an account and enable search to see results.";
    return;
  }
  const needle = query.value.trim().toLowerCase();
  for (const [id, title, text] of samples) {
    if (!grant.accounts.includes(id) || !title.toLowerCase().includes(needle)) continue;
    const row = document.createElement(read ? "details" : "div");
    const name = document.createElement(read ? "summary" : "strong");
    const source = document.createElement("small");
    name.textContent = title;
    source.textContent = accounts.find(input => input.value === id).closest("label").querySelector("span").textContent;
    name.append(source);
    row.append(name);
    if (read) {
      const body = document.createElement("p");
      body.textContent = text;
      row.append(body);
    }
    results.append(row);
  }
  status.textContent = !results.childElementCount ? "No matching titles in the shared accounts."
    : read ? "Open a title to read the sample item." : "Search only. Full content is hidden.";
}
query.addEventListener("input", simulate);

// Each preview starts with a different grant. The broker creates real grants only after consent.
const grants = {
  codex: { accounts: ["gmail-work", "github-studio", "gcalendar-work"], operations: ["search", "read"], resources: ["claude", "browser"] },
  claude: { accounts: [], operations: [], resources: ["browser"] },
  antigravity: { accounts: ["gmail-work", "github-studio", "gdrive-work"], operations: ["search", "read"] },
  "t3-code": { accounts: ["github-studio"], operations: ["search", "read"] },
  devin: { accounts: ["github-studio", "gdrive-work"], operations: ["read"] },
  grok: { accounts: ["gmail-personal"], operations: ["search"] },
  "hermes-agent": { accounts: ["gmail-personal", "gcalendar-work"], operations: ["search", "read"] },
  cursor: { accounts: ["github-studio", "outlook-consulting"], operations: ["search"] },
  "github-copilot": { accounts: ["github-studio"], operations: ["search", "read"] }
};

function renderAccess() {
  simulate();
  const grant = grants[harness.value];
  const name = harness.selectedOptions[0].textContent;
  harnessIcon.src = "/assets/" + harness.value + ".svg";
  for (const input of accounts) input.checked = grant.accounts.includes(input.value);
  for (const input of operations) input.checked = grant.operations.includes(input.value);
  for (const input of resources) input.checked = (grant.resources ?? []).includes(input.value);
  const extras = resources.filter(input => input.checked).map(input => input.closest("label").querySelector("span").textContent);
  bridge.disabled = extras.length !== resources.length;
  bridge.checked = !bridge.disabled && grant.bridge;
  resourceSummary.textContent = extras.length
    ? name + " can use " + extras.join(" and ") + "."
    : "No agents or tools shared.";
  if (!bridge.disabled) resourceSummary.textContent += bridge.checked
    ? " Claude can also use the browser for this app."
    : " Claude cannot use the browser.";
  shared.replaceChildren();
  if (!grant.accounts.length || !grant.operations.length) {
    heading.textContent = name + (extras.length ? " has no account access" : " has no access");
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = grant.accounts.length ? "Choose an operation to grant access." : "Choose an account to share.";
    shared.append(empty);
    return;
  }
  heading.textContent = name + " can " + grant.operations.join(" and ");
  for (const input of accounts.filter(input => input.checked)) {
    const label = input.closest("label");
    const item = document.createElement("li");
    item.append(label.querySelector("img").cloneNode(), label.querySelector("span").textContent);
    shared.append(item);
  }
}

harness.disabled = false;
document.querySelectorAll(".permissions fieldset").forEach(fieldset => { fieldset.disabled = false; });
harness.addEventListener("change", renderAccess);
document.querySelector(".grant-controls").addEventListener("change", event => {
  if (event.target === harness) return;
  grants[harness.value] = {
    accounts: accounts.filter(input => input.checked).map(input => input.value),
    operations: operations.filter(input => input.checked).map(input => input.value),
    resources: resources.filter(input => input.checked).map(input => input.value),
    bridge: resources.every(input => input.checked) && bridge.checked
  };
  renderAccess();
});
renderAccess();
