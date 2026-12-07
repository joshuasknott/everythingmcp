const copy = document.querySelector("#copy");
copy.addEventListener("click", async () => {
  const endpoint = document.querySelector("#endpoint");
  try {
    await navigator.clipboard.writeText(endpoint.textContent);
    copy.querySelector("span").textContent = "Copied";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(endpoint);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    copy.querySelector("span").textContent = "Selected";
  }
});
