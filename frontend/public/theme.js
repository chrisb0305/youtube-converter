// Apply the saved or system theme before first paint to avoid a flash.
(function () {
  try {
    var saved = localStorage.getItem("theme");
    var dark = saved ? saved === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.classList.toggle("dark", dark);
  } catch (e) {
    /* localStorage can be blocked; fall back to light mode. */
  }
})();
