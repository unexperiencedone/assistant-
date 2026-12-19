// Puts this visitor's download first, and lets a job on the map play its part of the film.
const ua = navigator.userAgent;
const os = /Windows/.test(ua) ? "windows" : /Linux|X11/.test(ua) && !/Android/.test(ua) ? "linux" : "";
if (os) document.documentElement.dataset.os = os;

const film = document.getElementById("film");
const start = Number((/[#&]t=(\d+)/.exec(location.hash) || [])[1]);
if (start) film.currentTime = start;
document.addEventListener("click", (event) => {
  const job = event.target.closest("[data-at]");
  if (!job) return;
  event.preventDefault();
  film.currentTime = Number(job.dataset.at);
  film.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  film.play().catch(() => {});
  film.focus({ preventScroll: true });
});
