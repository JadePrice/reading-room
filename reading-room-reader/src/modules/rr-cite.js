/**
 * rr-cite — shared "copy citation" control for the reading-room reader engine.
 *
 * Site-agnostic progressive enhancement. Each consuming plugin renders the
 * citation string server-side (crawlable, works with JS off) inside a button
 * carrying:
 *   data-rr-cite-copy                 marks the button for wiring
 *   data-cite="<formatted citation>"  the text copied to the clipboard
 *   data-cite-copied-label="Copied"   optional; label shown after a copy
 *
 * The button ships hidden; this reveals it only when some copy path exists,
 * so no-JS users still see the citation text and never a dead button. Copy
 * uses the Clipboard API and falls back to execCommand when that is missing
 * or refused; a failed copy says so instead of failing silently. Building the
 * citation string stays per-site; only the copy behavior is shared.
 *
 * Standalone: works with or without rr-reader.js loaded.
 */
(function () {
    "use strict";

    function legacyCopy(text) {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.top = "-1000px";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        var ok = false;
        try { ta.select(); ok = document.execCommand("copy"); } catch (e) { ok = false; }
        document.body.removeChild(ta);
        return ok;
    }

    function copyText(text) {
        if (window.RRReader && typeof window.RRReader.copyText === "function") {
            return window.RRReader.copyText(text);
        }
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
            return navigator.clipboard.writeText(text).then(
                function () { return true; },
                function () { return legacyCopy(text); }
            );
        }
        return Promise.resolve(legacyCopy(text));
    }

    function canCopy() {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") { return true; }
        try { return !!(document.queryCommandSupported && document.queryCommandSupported("copy")); }
        catch (e) { return false; }
    }

    function wire(btn) {
        if (btn.getAttribute("data-rr-cite-wired") === "1") { return; }
        btn.setAttribute("data-rr-cite-wired", "1");
        btn.hidden = false;
        var label = btn.textContent;
        var doneLabel = btn.getAttribute("data-cite-copied-label") || "Copied";
        var failLabel = btn.getAttribute("data-cite-failed-label") || "Copy failed, select the text";
        btn.addEventListener("click", function () {
            var text = btn.getAttribute("data-cite") || "";
            if (text === "") { return; }
            copyText(text).then(function (ok) {
                btn.textContent = ok ? doneLabel : failLabel;
                btn.setAttribute("data-copied", ok ? "1" : "0");
                setTimeout(function () {
                    btn.textContent = label;
                    btn.removeAttribute("data-copied");
                }, ok ? 2000 : 4000);
            });
        });
    }

    function wireSwitcher(switcher) {
        if (switcher.getAttribute("data-rr-switcher-wired") === "1") { return; }
        switcher.setAttribute("data-rr-switcher-wired", "1");
        switcher.hidden = false;

        var panel = switcher.closest ? (switcher.closest("#room-cite, .room__panel, section") || switcher.parentElement) : switcher.parentElement;
        var tabs = switcher.querySelectorAll("[role='tab'], .room__cite-tab");
        if (!tabs.length) { return; }

        var targetText = panel ? panel.querySelector("[data-rr-cite-target], .room__cite-text") : null;
        var copyBtn = panel ? panel.querySelector("[data-rr-cite-copy]") : null;
        var tabpanel = panel ? panel.querySelector("[role='tabpanel']") : null;

        function activateTab(tab) {
            for (var i = 0; i < tabs.length; i++) {
                tabs[i].setAttribute("aria-selected", "false");
                tabs[i].tabIndex = -1;
            }
            tab.setAttribute("aria-selected", "true");
            tab.tabIndex = 0;
            if (tabpanel && tab.id) {
                tabpanel.setAttribute("aria-labelledby", tab.id);
            }
            var citeText = tab.getAttribute("data-cite") || "";
            if (targetText && citeText) {
                targetText.textContent = citeText;
            }
            if (copyBtn && citeText) {
                copyBtn.setAttribute("data-cite", citeText);
            }
        }

        for (var i = 0; i < tabs.length; i++) {
            (function (idx) {
                var tab = tabs[idx];
                tab.addEventListener("click", function () {
                    activateTab(tab);
                });
                tab.addEventListener("keydown", function (e) {
                    var newIdx = -1;
                    if (e.key === "ArrowRight" || e.key === "Right") {
                        newIdx = (idx + 1) % tabs.length;
                    } else if (e.key === "ArrowLeft" || e.key === "Left") {
                        newIdx = (idx - 1 + tabs.length) % tabs.length;
                    } else if (e.key === "Home") {
                        newIdx = 0;
                    } else if (e.key === "End") {
                        newIdx = tabs.length - 1;
                    }
                    if (newIdx >= 0) {
                        e.preventDefault();
                        tabs[newIdx].focus();
                        activateTab(tabs[newIdx]);
                    }
                });
            })(i);
        }
    }

    function init() {
        var switchers = document.querySelectorAll(".room__cite-switcher, [data-rr-cite-switcher]");
        for (var s = 0; s < switchers.length; s++) { wireSwitcher(switchers[s]); }

        if (!canCopy()) { return; }
        var btns = document.querySelectorAll("[data-rr-cite-copy]");
        for (var i = 0; i < btns.length; i++) { wire(btns[i]); }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
