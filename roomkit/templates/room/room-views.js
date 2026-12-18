(function () {
  "use strict";
  // layout.views: "Viewed by 214 visitors", low in the record's details. The site's route
  // counts a person once per record per day and answers with the number. A browser that asks
  // not to be tracked is shown the number and not counted. No cookie and no storage here.
  // Any failure leaves the line hidden.
  var line = document.querySelector("[data-room-visitors]");
  if (!line || !window.fetch) { return; }
  var quiet = navigator.globalPrivacyControl === true || navigator.doNotTrack === "1";
  var sent = false;
  var ask = function () {
    if (sent || document.visibilityState !== "visible") { return; }  // a tab nobody has looked at is not a visit
    sent = true;
    window.fetch(line.getAttribute("data-room-visitors"), {
      method: "POST",
      credentials: "omit",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slug: line.getAttribute("data-slug"), count: !quiet })
    }).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      var n = d && d.visitors;
      if (typeof n !== "number" || !(n > 0)) { return; }
      line.querySelector("[data-room-visitors-n]").textContent = n.toLocaleString("en-US") + (n === 1 ? " visitor" : " visitors");
      line.hidden = false;
    }).catch(function () {});
  };
  document.addEventListener("visibilitychange", ask);
  ask();
}());
