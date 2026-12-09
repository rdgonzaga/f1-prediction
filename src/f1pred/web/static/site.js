document.querySelectorAll("[data-countdown]").forEach(function (el) {
  var at = Date.parse(el.getAttribute("data-countdown"));
  if (isNaN(at)) return;
  function tick() {
    var left = at - Date.now();
    if (left <= 0) { el.hidden = true; if (el.nextElementSibling && el.nextElementSibling.className === "countdown-note") el.nextElementSibling.hidden = true; return; }
    var d = Math.floor(left / 864e5), h = Math.floor(left / 36e5) % 24, m = Math.floor(left / 6e4) % 60;
    el.innerHTML = "<span><b>" + d + "</b>days</span><span><b>" + h + "</b>hours</span><span><b>" + m + "</b>min</span>";
  }
  tick();
  setInterval(tick, 30000);
});

(function () {
  var sprint = document.getElementById("show-sprint"), race = document.getElementById("show-race");
  if (!sprint || !race) return;
  if (location.hash === "#sprint") sprint.checked = true;
  sprint.addEventListener("change", function () { history.replaceState(null, "", "#sprint"); });
  race.addEventListener("change", function () { history.replaceState(null, "", location.pathname + location.search); });
})();
