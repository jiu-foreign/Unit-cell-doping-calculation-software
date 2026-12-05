/* Job page: poll status endpoint and refresh the log tail while running. */
(function () {
  "use strict";

  var root = document.getElementById("job-root");
  if (!root) return;

  var jobId = root.dataset.jobId;
  var currentStatus = root.dataset.status;
  var timer = null;
  var inFlight = false;

  var badge = document.getElementById("job-status-badge");
  var phaseEl = document.getElementById("job-phase");
  var logEl = document.getElementById("log-tail");
  var stderrEl = document.getElementById("stderr-tail");

  var STATUS_CLASSES = ["badge-queued", "badge-running", "badge-done", "badge-error", "badge-unknown"];
  var STATUS_LABELS = { queued: "排队中", running: "运行中", done: "已完成", error: "出错" };

  function setStatus(status) {
    if (!badge) return;
    STATUS_CLASSES.forEach(function (name) { badge.classList.remove(name); });
    var cls = STATUS_LABELS[status] ? status : "unknown";
    badge.classList.add("badge-" + cls);
    badge.textContent = STATUS_LABELS[status] || status;
  }

  function nearBottom(el) {
    if (!el) return true;
    return el.scrollTop + el.clientHeight >= el.scrollHeight - 40;
  }

  function setLog(el, text, follow) {
    if (!el || typeof text !== "string" || !text) return;
    var stick = follow && nearBottom(el);
    if (el.textContent !== text) el.textContent = text;
    if (stick) el.scrollTop = el.scrollHeight;
  }

  function poll() {
    if (inFlight) return;
    inFlight = true;
    fetch("/api/jobs/" + encodeURIComponent(jobId), { cache: "no-store" })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        setStatus(data.status);
        if (phaseEl && data.phase) phaseEl.textContent = data.phase;
        setLog(logEl, data.log, true);
        if (stderrEl) {
          setLog(stderrEl, data.stderr_tail, false);
          var details = stderrEl.closest("details");
          if (details && data.stderr_tail) details.open = true;
        }
        if (data.status !== currentStatus && (data.status === "done" || data.status === "error")) {
          stop();
          window.location.reload();
          return;
        }
        currentStatus = data.status;
        if (!data.refresh) stop();
      })
      .catch(function () {
        /* transient network/JSON error: keep the previous view and retry */
      })
      .finally(function () {
        inFlight = false;
      });
  }

  function stop() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  if (currentStatus === "queued" || currentStatus === "running") {
    timer = setInterval(poll, 1500);
    poll();
  }
})();
