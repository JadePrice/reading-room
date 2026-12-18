(function () {
  "use strict";
  if (!("serviceWorker" in navigator) || location.protocol === "file:") { return; }
  var meta = document.querySelector('meta[name="room-sw"]');
  if (!meta) { return; }
  var raw = (meta.getAttribute("content") || "").trim();
  if (!raw) { return; }
  var isJs = /\.js(\?|$)/.test(raw);
  var swUrl = isJs ? raw : (raw.replace(/\/+$/, "") + "/sw.js");
  var scope = (meta.getAttribute("data-scope") || (isJs ? raw.replace(/[^/]*$/, "") : raw)).trim() || "/";
  if (scope.charAt(scope.length - 1) !== "/") { scope += "/"; }
  function register() {
    navigator.serviceWorker.register(swUrl, { scope: scope }).catch(function () {});
  }
  if (document.readyState === "complete") {
    register();
  } else {
    window.addEventListener("load", register);
  }
})();
