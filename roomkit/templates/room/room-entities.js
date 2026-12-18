(function () {
  "use strict";
  var root = document.querySelector("[data-room-entities-index]");
  var controls = document.querySelector("[data-room-econtrols]");
  if (!root || !controls) return;
  var items = Array.prototype.slice.call(root.querySelectorAll("[data-room-entity-item]"));
  var groups = Array.prototype.slice.call(root.querySelectorAll("[data-room-entity-group]"));
  var search = controls.querySelector("[data-room-eq]");
  var status = controls.querySelector("[data-room-estatus]");
  var empty = root.querySelector("[data-room-eempty]");
  var sort = controls.querySelector("[data-room-esort]");
  items.forEach(function (item, i) { item.dataset.roomI = String(i); });
  var total = items.length;
  function activeFilter() {
    var button = controls.querySelector("[data-room-efilter][aria-pressed='true']");
    return button ? button.getAttribute("data-room-efilter") : "";
  }
  function order() {
    var mode = sort ? sort.value : "default";
    root.querySelectorAll(".room__chips").forEach(function (list) {
      Array.prototype.slice.call(list.children).sort(function (a, b) {
        if (mode === "count-desc") {
          var count = Number(b.dataset.roomCount || 0) - Number(a.dataset.roomCount || 0);
          if (count) return count;
        } else if (mode === "alpha") {
          return (a.querySelector(".room__item-label").textContent || "").localeCompare(
            b.querySelector(".room__item-label").textContent || "");
        }
        return Number(a.dataset.roomI || 0) - Number(b.dataset.roomI || 0);
      }).forEach(function (item) { list.appendChild(item); });
    });
  }
  function show() {
    var query = search ? search.value.trim().toLowerCase().split(/\s+/).filter(Boolean) : [];
    var filter = activeFilter();
    var shown = 0;
    items.forEach(function (item) {
      var haystack = (item.dataset.roomMatch || "").toLowerCase();
      var tags = (item.dataset.roomTags || "").split(/\s+/).filter(Boolean);
      var match = query.every(function (word) { return haystack.indexOf(word) !== -1; });
      if (filter && filter !== "all" && tags.length && tags.indexOf(filter) === -1) match = false;
      item.hidden = !match;
      if (match) shown++;
    });
    groups.forEach(function (group) {
      group.hidden = !group.querySelector("[data-room-entity-item]:not([hidden])");
    });
    if (empty) empty.hidden = shown !== 0;
    if (status) {
      var active = query.length || (filter && filter !== "all");
      status.textContent = active
        ? (status.dataset.roomEstatus || "").replace("{shown}", shown).replace("{total}", total)
        : "";
    }
  }
  controls.querySelectorAll("[data-room-efilter]").forEach(function (button) {
    button.addEventListener("click", function () {
      controls.querySelectorAll("[data-room-efilter]").forEach(function (b) {
        b.setAttribute("aria-pressed", b === button ? "true" : "false");
      });
      show();
    });
  });
  if (search) search.addEventListener("input", show);
  if (sort) sort.addEventListener("change", function () { order(); show(); });
  order();
  controls.hidden = false;
  show();
}());
