const navigation = document.querySelector(".contents");
const toggle = document.getElementById("contents-toggle");
const links = document.getElementById("section-links");
const sectionLinks = [...links.querySelectorAll("a")];
const sections = sectionLinks.map(link => document.getElementById(link.hash.slice(1)));
const narrow = matchMedia("(max-width: 60rem)");

function expand(open) {
  links.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
  if (!open) navigation.scrollTop = 0;
}

function layout() {
  navigation.querySelector("strong").hidden = narrow.matches;
  toggle.hidden = !narrow.matches;
  expand(!narrow.matches);
}

toggle.addEventListener("click", () => {
  toggle.focus({preventScroll:true});
  expand(links.hidden);
});
navigation.addEventListener("keydown", event => {
  if (event.key === "Escape" && narrow.matches) {
    expand(false);
    toggle.focus();
  }
});
links.addEventListener("click", event => {
  if (narrow.matches && event.target.closest("a")) expand(false);
});
document.addEventListener("click", event => {
  if (narrow.matches && !links.hidden && !navigation.contains(event.target)) expand(false);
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
    if (!narrow.matches && !navigation.matches(":focus-within")) {
      const panel = navigation.getBoundingClientRect();
      const row = active.getBoundingClientRect();
      if (row.bottom > panel.bottom) navigation.scrollTop += row.bottom - panel.bottom;
      if (row.top < panel.top) navigation.scrollTop -= panel.top - row.top;
    }
  }
}
addEventListener("scroll", updateCurrent, {passive: true});
addEventListener("resize", updateCurrent);
updateCurrent();

// The walkthrough is silent. Some engines leave the default text track
// disabled until playback, so initialise it once, before the first play.
const captions = document.querySelector('#checkout track[default]');
if (captions?.track?.mode === 'disabled' && captions.parentElement.paused) {
  captions.track.mode = 'showing';
}
