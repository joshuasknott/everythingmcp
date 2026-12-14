const navigation = document.querySelector(".contents");
const toggle = document.getElementById("contents-toggle");
const links = document.getElementById("section-links");
const sectionLinks = [...links.querySelectorAll("a")];
const sections = sectionLinks.map(link => document.getElementById(link.hash.slice(1)));
const narrow = matchMedia("(max-width: 60rem)");

function expand(open) {
  links.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
}

function layout() {
  navigation.querySelector("strong").hidden = narrow.matches;
  toggle.hidden = !narrow.matches;
  expand(!narrow.matches);
}

toggle.addEventListener("click", () => expand(links.hidden));
navigation.addEventListener("keydown", event => {
  if (event.key === "Escape" && narrow.matches) {
    expand(false);
    toggle.focus();
  }
});
links.addEventListener("click", event => {
  if (narrow.matches && event.target.closest("a")) expand(false);
});
narrow.addEventListener("change", layout);
layout();

let current;
function updateCurrent() {
  const last = document.documentElement.scrollHeight - scrollY - innerHeight < 2;
  const index = last ? sections.length - 1 : sections.findLastIndex(item =>
    item.getBoundingClientRect().top < innerHeight * .3);
  const active = sectionLinks[Math.max(0, index)];
  if (current !== active) {
    current?.removeAttribute("aria-current");
    active.setAttribute("aria-current", "location");
    current = active;
  }
}
addEventListener("scroll", updateCurrent, {passive: true});
addEventListener("resize", updateCurrent);
updateCurrent();
