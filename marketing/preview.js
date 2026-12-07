const endpoint = document.querySelector("#endpoint");
const copyStatus = document.querySelector("#copy-status");
const copyTimers = new WeakMap();

for (const button of document.querySelectorAll("[data-copy]")) {
  button.addEventListener("click", async () => {
    let feedback = "Copied";
    try {
      await navigator.clipboard.writeText(endpoint.textContent);
    } catch {
      const localCode = button.parentElement.querySelector("code");
      const range = document.createRange();
      range.selectNodeContents(localCode);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      feedback = "Selected";
    }
    const label = button.querySelector("span");
    if (label) label.textContent = feedback;
    button.dataset.feedback = feedback;
    copyStatus.textContent = feedback === "Copied" ? "Endpoint copied to clipboard." : "Endpoint selected for copying.";
    clearTimeout(copyTimers.get(button));
    copyTimers.set(button, setTimeout(() => {
      if (label) label.textContent = "Copy";
      delete button.dataset.feedback;
    }, 1800));
  });
}

const map = document.querySelector(".map");
let openIcon;
function closeIcon() {
  if (!openIcon) return;
  openIcon.classList.remove("is-open");
  openIcon.classList.add("dismissed");
  openIcon = null;
}
map.addEventListener("click", event => {
  const icon = event.target.closest(".map-icon");
  const wasOpen = icon && icon === openIcon;
  closeIcon();
  if (!icon || wasOpen) return;
  icon.classList.remove("dismissed");
  icon.classList.add("is-open");
  openIcon = icon;
});
for (const icon of map.querySelectorAll(".map-icon")) {
  icon.addEventListener("pointerenter", () => icon.classList.remove("dismissed"));
  icon.addEventListener("focus", () => icon.classList.remove("dismissed"));
  icon.addEventListener("blur", () => { if (icon === openIcon) closeIcon(); });
}
document.addEventListener("pointerdown", event => {
  if (!event.target.closest(".map-icon")) closeIcon();
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    map.querySelectorAll(".map-icon:hover, .map-icon:focus").forEach(icon => icon.classList.add("dismissed"));
    closeIcon();
  }
});

const harness = document.querySelector("#harness");
const harnessIcon = document.querySelector("#harness-icon");
const choices = [...document.querySelectorAll(".permissions input")];
const shared = document.querySelector("#shared");
// This public walkthrough keeps each harness's selections in this page only.
const grants = new Map([["codex", new Set(choices.filter(input => input.defaultChecked).map(input => input.value))]]);

function renderAccess() {
  harnessIcon.src = "/assets/" + harness.value + ".svg";
  const selected = grants.get(harness.value);
  shared.replaceChildren();
  for (const input of choices) {
    input.checked = selected?.has(input.value) ?? false;
    if (input.checked) {
      const label = input.closest("label");
      const item = document.createElement("li");
      item.append(label.querySelector("img").cloneNode(), label.querySelector("span").textContent);
      shared.append(item);
    }
  }
  if (!shared.childElementCount) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = "No accounts shared";
    shared.append(empty);
  }
}

harness.addEventListener("change", renderAccess);
document.querySelector(".permissions fieldset").addEventListener("change", () => {
  grants.set(harness.value, new Set(choices.filter(input => input.checked).map(input => input.value)));
  renderAccess();
});
renderAccess();
