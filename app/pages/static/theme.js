// Light or dark, set before the page is drawn so nothing flashes. Follows the device until someone presses the button.
(() => {
  const root = document.documentElement, bar = document.querySelector("meta[name=theme-color]"), device = matchMedia("(prefers-color-scheme: dark)");
  let chosen = null, latest = null;
  const isDark = () => (chosen ? chosen === "dark" : device.matches);
  function show() {
    try { chosen = localStorage.getItem("theme") || chosen; } catch {}  // private windows may refuse to remember
    root.dataset.theme = isDark() ? "dark" : "light";
    bar.content = bar.dataset[root.dataset.theme];
    document.querySelectorAll(".theme[aria-label]").forEach(b => b.setAttribute("aria-pressed", isDark()));
  }
  show();
  device.addEventListener("change", show);
  addEventListener("storage", show);  // changed in another tab
  addEventListener("pageshow", show);  // came back with the Back button
  addEventListener("DOMContentLoaded", show);
  addEventListener("click", e => {
    if (!e.target.closest(".theme")) return;
    chosen = isDark() ? "light" : "dark";
    try { localStorage.setItem("theme", chosen); } catch {}
    if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) return show();
    root.classList.add("fading");  // base.css: the old look fades into the new one, the whole page at once
    const fade = latest = document.startViewTransition(show);
    fade.ready.catch(() => {});  // pressed again before the fade began: nothing is wrong
    fade.finished.finally(() => { if (fade === latest) root.classList.remove("fading"); });
  });
})();
