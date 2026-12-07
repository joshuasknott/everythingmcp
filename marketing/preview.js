const map = document.querySelector(".map");
const harness = document.querySelector("#harness");
const harnessIcon = document.querySelector("#harness-icon");
const accounts = [...document.querySelectorAll("#account-choices input")];
const operations = [...document.querySelectorAll("#operations input")];
const heading = document.querySelector("#grant-heading");
const shared = document.querySelector("#shared");

// Each preview starts with a different grant. The broker creates real grants only after consent.
const grants = {
  codex: { accounts: ["gmail-work", "github-studio"], operations: ["search", "read"] },
  claude: { accounts: ["gmail-work"], operations: ["read"] },
  antigravity: { accounts: ["gmail-work", "github-studio"], operations: ["search"] },
  "t3-code": { accounts: ["github-studio"], operations: ["search", "read"] },
  devin: { accounts: ["github-studio"], operations: ["read"] },
  grok: { accounts: ["gmail-personal"], operations: ["search"] },
  "hermes-agent": { accounts: ["gmail-personal"], operations: ["search", "read"] },
  cursor: { accounts: ["github-studio"], operations: ["search"] },
  "github-copilot": { accounts: ["github-studio"], operations: ["search", "read"] }
};

function renderAccess() {
  const grant = grants[harness.value];
  const name = harness.selectedOptions[0].textContent;
  harnessIcon.src = "/assets/" + harness.value + ".svg";
  for (const input of accounts) input.checked = grant.accounts.includes(input.value);
  for (const input of operations) input.checked = grant.operations.includes(input.value);
  shared.replaceChildren();
  if (!grant.accounts.length || !grant.operations.length) {
    heading.textContent = name + " has no access";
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
document.querySelector(".grant-controls").addEventListener("change", () => {
  grants[harness.value] = {
    accounts: accounts.filter(input => input.checked).map(input => input.value),
    operations: operations.filter(input => input.checked).map(input => input.value)
  };
  renderAccess();
});
renderAccess();

let openIcon;
function closeTip() {
  if (!openIcon) return;
  openIcon.classList.remove("is-open");
  openIcon.classList.add("dismissed");
  openIcon = null;
}

map.addEventListener("click", event => {
  const icon = event.target.closest(".map-icon");
  const wasOpen = icon === openIcon;
  closeTip();
  if (!icon) return;
  if (icon.dataset.harness) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    harness.value = icon.dataset.harness;
    renderAccess();
    // Follow the native fragment, then put keyboard users at the selected control.
    requestAnimationFrame(() => harness.focus({ preventScroll: true }));
    return;
  }
  if (wasOpen) return;
  icon.classList.remove("dismissed");
  icon.classList.add("is-open");
  openIcon = icon;
});

for (const icon of map.querySelectorAll(".map-icon")) {
  icon.addEventListener("pointerenter", () => {
    if (openIcon !== icon) closeTip();
    icon.classList.remove("dismissed");
  });
  icon.addEventListener("focus", () => icon.classList.remove("dismissed"));
  icon.addEventListener("blur", () => { if (icon === openIcon) closeTip(); });
}
document.addEventListener("pointerdown", event => {
  if (!event.target.closest(".map-icon")) closeTip();
});
document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  closeTip();
  map.querySelectorAll(".map-icon:hover, .map-icon:focus").forEach(icon => icon.classList.add("dismissed"));
});
