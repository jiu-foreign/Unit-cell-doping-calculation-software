/* Front-page dynamic dopant rows. */
(function () {
  "use strict";

  var rowsContainer = document.getElementById("dopant-rows");
  var template = document.getElementById("dopant-row-template");
  var addButton = document.getElementById("add-dopant-row");
  var form = document.getElementById("run-form");
  var submitButton = document.getElementById("submit-button");
  var MAX_ROWS = 8;

  function bindRemove(row) {
    var button = row.querySelector(".remove-row");
    if (!button) return;
    button.addEventListener("click", function () {
      var rows = rowsContainer.querySelectorAll(".dopant-row");
      if (rows.length <= 1) {
        // Keep at least one row: clear it instead of removing it.
        row.querySelectorAll("input").forEach(function (input) { input.value = ""; });
        var select = row.querySelector("select");
        if (select) select.value = "count";
        return;
      }
      row.remove();
    });
  }

  if (rowsContainer) {
    rowsContainer.querySelectorAll(".dopant-row").forEach(bindRemove);
  }

  if (addButton && rowsContainer && template) {
    addButton.addEventListener("click", function () {
      var count = rowsContainer.querySelectorAll(".dopant-row").length;
      if (count >= MAX_ROWS) {
        window.alert("最多支持 " + MAX_ROWS + " 行掺杂设置。");
        return;
      }
      var fragment = template.content.cloneNode(true);
      var row = fragment.querySelector(".dopant-row");
      rowsContainer.appendChild(fragment);
      bindRemove(row);
      var firstInput = row.querySelector('input[name="dopant_element"]');
      if (firstInput) firstInput.focus();
    });
  }

  if (form && submitButton) {
    form.addEventListener("submit", function () {
      submitButton.disabled = true;
      submitButton.textContent = "提交中…";
    });
  }
})();
