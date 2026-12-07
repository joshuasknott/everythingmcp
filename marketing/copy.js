const status = document.getElementById("copy-status");
for (const button of document.querySelectorAll("button[data-copy]")) {
  const code = document.getElementById(button.dataset.copy);
  const caption = button.querySelector("span");
  let resetTimer;
  button.hidden = false;
  button.addEventListener("click", async () => {
    clearTimeout(resetTimer);
    let message;
    try {
      await navigator.clipboard.writeText(code.textContent);
      caption.textContent = "Copied";
      message = "Copied to clipboard.";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      caption.textContent = "Selected";
      message = "Text selected. Use your device’s Copy command.";
    }
    status.textContent = message;
    resetTimer = setTimeout(() => {
      caption.textContent = "Copy";
      status.textContent = "";
    }, 2400);
  });
}
