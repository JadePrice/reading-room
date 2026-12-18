(function () {
    'use strict';

    if (!window.RRReader) {
        return;
    }

    // Below this viewport width the two-page spread is forced off: a book spread
    // needs horizontal room, so phones always read one page at a time regardless
    // of the saved preference (archive.org BookReader does the same). At or above
    // it the spread is the default (0.9.0, again as BookReader opens a book) until
    // the visitor picks a view with the toggle; that choice is kept.
    var SPREAD_MIN_WIDTH = 760;
    var VIEW_PREF_KEY = 'rrReaderView';
    var LOAD_SLOW_MS = 20000;
    var PDFJS_FALLBACK = 'fallback-3.11.174';   // in vendor/pdfjs/, for browsers pdf.js 6 does not support

    function el(tag, cls, attrs) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (attrs) {
            Object.keys(attrs).forEach(function (k) { node.setAttribute(k, attrs[k]); });
        }
        return node;
    }

    // Button symbols: drawn as SVG nodes (no icon font, no innerHTML), hidden from
    // assistive tech. The button's aria-label is its name, and its
    // title shows the name on hover.
    var ICONS = {
        prev: 'M15 5l-7 7 7 7', next: 'M9 5l7 7-7 7', minus: 'M5 12h14', plus: 'M5 12h14M12 5v14',
        spread: 'M12 6v13M12 6C10 4.500 6.500 4 3 4.500v13C6.500 17 10 17.500 12 19c2-1.500 5.500-2 9-1.500v-13C17.500 4 14 4.500 12 6z',
        scroll: 'M6 3h12v7H6zM6 14h12v7M6 21v-7',
        rotate: 'M20 4v5h-5M19.500 9A8 8 0 1 0 20 13.500',
        adjust: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 4.500v5M9 14.500v5',
        download: 'M12 4v11M8 11l4 4 4-4M5 20h14',
        share: 'M12 15V4M8 8l4-4 4 4M5 12v8h14v-8',
        list: 'M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1',
        search: 'M10.500 4a6.500 6.500 0 1 0 0 13a6.500 6.500 0 0 0 0-13zM15.500 15.500L21 21',
        more: 'M4 7h16M4 12h16M4 17h16',
        text: 'M5 7V4h14v3M12 4v16M9 20h6',
        cite: 'M9 7H4v6h5zm0 6c0 3-2 4-4 4M20 7h-5v6h5zm0 6c0 3-2 4-4 4',
        enlarge: 'M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7', close: 'M5 5l14 14M19 5L5 19',
        full: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5'
    };
    function face(btn, icon, label) {
        while (btn.firstChild) { btn.removeChild(btn.firstChild); }
        var ns = 'http://www.w3.org/2000/svg';
        var svg = document.createElementNS(ns, 'svg');
        svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('class', 'rr-reader__icon');
        svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('focusable', 'false');
        var path = document.createElementNS(ns, 'path');
        path.setAttribute('d', ICONS[icon]); svg.appendChild(path); btn.appendChild(svg);
        if (label) { var t = el('span', 'rr-reader__btn-label'); t.textContent = label; btn.appendChild(t); }
    }

    // How a page's text was made, as pages.json says it (`source`). A page without one
    // says it is not recorded: the reader never guesses.
    var TEXT_SOURCES = {
        'pdf-text': 'Text stored in the PDF file',
        'apple-vision': 'Read from the page image by Apple Vision (OCR)',
        'tesseract': 'Read from the page image by Tesseract (OCR)',
        'doctr': 'Read from the page image by docTR (OCR)'
    };

    // The visitor's saved view: 'single', 'spread', 'scroll', or null when they never
    // chose one (or storage is blocked), which means the default.
    function readPref() {
        try {
            var v = window.localStorage.getItem(VIEW_PREF_KEY);
            return (v === 'spread' || v === 'single' || v === 'scroll') ? v : null;
        }
        catch (e) { return null; }
    }
    function writePref(mode) {
        try { window.localStorage.setItem(VIEW_PREF_KEY, mode); } catch (e) {}
    }

    // Complete reader stylesheet, injected once. Self-sufficient: the engine
    // owns all its styling so it works on any site. Colors are CSS custom
    // properties (--rr-*) with the site A oklch palette as fallbacks, so it looks
    // correct unstyled; each site maps its own palette onto --rr-* via a bridge.
    // The text-layer rules mirror pdf.js pdf_viewer.css (transparent selectable
    // spans over the canvas); the book rules lay out the two-page spread.
    function injectStylesOnce() {
        if (document.getElementById('rr-reader-pdf-css')) { return; }
        var css = [
            // --- container + toolbar + controls (tokenized, site A fallbacks) ---
            '.rr-reader--mounted{display:grid;grid-template-columns:minmax(0,1fr);gap:.75rem;border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:4px;background:var(--rr-paper,oklch(97% .008 85));color:var(--rr-ink,oklch(25% .02 60));padding:.85rem;}',
            '.rr-reader__toolbar{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;}',
            '.rr-reader__btn{min-height:44px;min-width:44px;padding:.5rem .95rem;border:1px solid var(--rr-ink,oklch(25% .02 60));border-radius:3px;background:var(--rr-ink,oklch(25% .02 60));color:var(--rr-paper,oklch(97% .008 85));font-family:var(--rr-mono,ui-monospace,Menlo,Consolas,monospace);font-size:.85rem;letter-spacing:.03em;cursor:pointer;}',
            '.rr-reader__btn:hover:not(:disabled){background:var(--rr-accent,oklch(48% .13 25));border-color:var(--rr-accent,oklch(48% .13 25));}',
            '.rr-reader__btn:disabled{opacity:.4;cursor:default;}',
            '.rr-reader__bar{border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:3px;background:var(--rr-paper-raised,oklch(99% .004 85));padding:.35rem .75rem .6rem;min-width:0;}',
            '.rr-reader__bar .rr-reader__toolbar{justify-content:space-between;}',
            // The words stay in the DOM for nobody to see: aria-label names the
            // button and title shows the name on hover. "Cite page" keeps its word.
            '.rr-reader__toolbar .rr-reader__btn:not(.rr-reader__btn--cite) .rr-reader__btn-label{display:none;}',
            '.rr-reader__toolbar .rr-reader__btn:not(.rr-reader__btn--cite){padding:.5rem;}',
            '.rr-reader__btn--turn{border-radius:999px;}',
            '.rr-reader__toolbar .rr-reader__btn--tool:not([aria-pressed="true"]){border-color:transparent;}',
            '.rr-reader__canvas{filter:var(--rr-adjust,none);}',
            '.rr-reader__adjust{border:0;margin:0;padding:.25rem 0;min-width:0;}',
            '.rr-reader__sect-title{margin:0 0 .25rem;font-weight:600;}',
            '.rr-reader__dl{display:block;width:100%;box-sizing:border-box;min-height:44px;padding:.5rem 0;border:0;border-top:1px solid var(--rr-rule,oklch(85% .012 80));background:none;color:inherit;font:inherit;text-align:left;text-decoration:underline;text-underline-offset:.15em;cursor:pointer;}',
            '.rr-reader__dl:focus-visible{outline:2px solid var(--rr-focus,oklch(48% .13 25));outline-offset:2px;}',
            '.rr-reader__dl-note{display:block;font-size:.9rem;color:var(--rr-ink-soft,oklch(45% .02 60));}',
            '.rr-reader__adjust legend{float:left;width:100%;padding:.25rem 0;font-weight:600;}',
            '.rr-reader__dial{display:flex;align-items:center;gap:.6rem;min-height:44px;clear:both;cursor:pointer;}',
            '.rr-reader__dial input[type="range"]{flex:1 1 auto;min-width:0;min-height:44px;margin:0;accent-color:var(--rr-ink,oklch(25% .02 60));}',
            '.rr-reader__dial input[type="checkbox"]{width:1.35rem;height:1.35rem;margin:0;accent-color:var(--rr-accent,oklch(48% .13 25));}',
            '.rr-reader__dial input:focus-visible{outline:2px solid var(--rr-focus,oklch(48% .13 25));outline-offset:2px;}',
            '.rr-reader__dial-out{min-width:3.2rem;text-align:right;font-variant-numeric:tabular-nums;}',
            '.rr-reader__adjust .rr-reader__find-cite:disabled{opacity:.5;cursor:default;}',
            '.rr-reader__adjust-note{margin:.4rem 0;font-size:.9rem;color:var(--rr-ink-soft,oklch(45% .02 60));}',
            '.rr-reader__btn--adjust.is-active{border-color:var(--rr-accent,oklch(48% .13 25))!important;}',
            '.rr-reader__share{position:relative;display:flex;}',
            '.rr-reader__share-pop{position:absolute;right:0;bottom:calc(100% + 6px);z-index:6;width:min(17rem,72vw);display:flex;flex-direction:column;align-items:stretch;gap:.4rem;padding:.6rem;border:1px solid var(--rr-control-border,var(--rr-ink-soft,oklch(45% .02 60)));border-radius:3px;background:var(--rr-paper,oklch(97% .008 85));color:var(--rr-ink,oklch(25% .02 60));box-shadow:0 2px 12px rgba(0,0,0,.25);}',
            '.rr-reader__share-pop[hidden]{display:none;}',
            '.rr-reader__share-pop .rr-reader__find-cite{margin:0;}',
            '.rr-reader__share-said:empty{display:none;}',
            '.rr-reader__panel[hidden]{display:none;}',
            '.rr-reader__panel{min-width:0;padding:.25rem .75rem;border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:3px;background:var(--rr-paper-raised,oklch(99% .004 85));}',
            '.rr-reader__panel .rr-reader__find-input{flex:1 1 10rem;min-width:0;}',
            '@media (max-width:759px){.rr-reader__panel{max-height:45vh;overflow:auto;}}',
            '@media (min-width:760px){.rr-reader--panel-open:not(.rr-reader--lightbox):not(:fullscreen){grid-template-columns:19rem minmax(0,1fr);}',
            '.rr-reader--panel-open:not(.rr-reader--lightbox):not(:fullscreen)>*{grid-column:1/-1;}',
            '.rr-reader--panel-open:not(.rr-reader--lightbox):not(:fullscreen)>.rr-reader__panel{grid-column:1;grid-row:1;max-height:max(22rem,calc(100vh - var(--rr-stage-chrome,10rem)));overflow:auto;}',
            '.rr-reader--panel-open:not(.rr-reader--lightbox):not(:fullscreen)>.rr-reader__stage{grid-column:2;grid-row:1;}}',
            '.rr-reader--lightbox .rr-reader__panel,.rr-reader:fullscreen .rr-reader__panel{flex:0 0 auto;max-height:40vh;overflow:auto;}',
            '.rr-reader__track{position:relative;flex:1 1 auto;min-width:0;display:flex;}',
            '.rr-reader__track .rr-reader__scrub-range{width:100%;}',
            '.rr-reader__tick{position:absolute;top:calc(50% + 7px);width:2px;height:8px;margin-left:-1px;background:var(--rr-ink-soft,oklch(45% .02 60));pointer-events:none;}',
            // Turning pages is the filled pair; views and tools are outlined, and
            // a view that is on is filled, so the two kinds never look alike.
            '.rr-reader__btn{display:inline-flex;align-items:center;justify-content:center;gap:.4rem;}',
            '.rr-reader__icon{width:1.25rem;height:1.25rem;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;}',
            '.rr-reader__group{display:flex;align-items:center;gap:.35rem;}',
            '.rr-reader__group+.rr-reader__group{padding-left:.6rem;border-left:1px solid var(--rr-rule,oklch(85% .012 80));}',
            '.rr-reader__btn--tool{background:transparent;color:var(--rr-ink,oklch(25% .02 60));border-color:var(--rr-control-border,var(--rr-ink-soft,oklch(45% .02 60)));}',
            '.rr-reader__btn--tool:hover:not(:disabled){color:var(--rr-paper,oklch(97% .008 85));}',
            '.rr-reader__btn--zoom{min-width:44px;padding:.5rem .75rem;font-size:1.1rem;line-height:1;}',
            '.rr-reader__btn:focus-visible,.rr-reader__stage:focus-visible,.rr-reader__find-hit:focus-visible,.rr-reader__find-cite:focus-visible,.rr-reader__cite:focus-visible,.rr-reader input.rr-reader__page-input:focus-visible,.rr-reader input.rr-reader__find-input:focus-visible{outline:2px solid var(--rr-focus,oklch(48% .13 25));outline-offset:2px;}',
            '.rr-reader__btn[aria-pressed="true"]{background:var(--rr-accent,oklch(48% .13 25));border-color:var(--rr-accent,oklch(48% .13 25));color:#fff;}',
            '.rr-reader__chapters ol{list-style:none;margin:0;padding:0;}',
            '.rr-reader__chapter{display:flex;justify-content:space-between;gap:.75rem;width:100%;box-sizing:border-box;min-height:44px;align-items:center;padding:.4rem .5rem;border:0;border-left:3px solid transparent;border-top:1px solid var(--rr-rule,oklch(85% .012 80));background:none;color:inherit;font:inherit;text-align:left;cursor:pointer;}',
            '.rr-reader__chapter:hover{text-decoration:underline;}',
            '.rr-reader__chapter[aria-current]{border-left-color:var(--rr-accent,oklch(48% .13 25));font-weight:600;}',
            '.rr-reader__chapter:focus-visible{outline:2px solid var(--rr-focus,oklch(48% .13 25));outline-offset:-2px;}',
            '.rr-reader__chapter-page{flex:none;color:var(--rr-ink-soft,oklch(45% .02 60));font-variant-numeric:tabular-nums;}',
            // Scroll view: every page has its place, only the ones near are drawn.
            '.rr-reader__stage.is-scroll{display:block;overflow-anchor:none;}',
            '@media (max-width:759px){.rr-reader__stage.is-scroll{height:70vh;max-height:none;}}',
            '.rr-reader__leaf{position:relative;margin:0 auto 12px;background:#fff;box-shadow:0 1px 8px rgba(0,0,0,.18);}',
            '.rr-reader__leaf .rr-reader__canvas{box-shadow:none;}',
            // A page still on its way says so, after a moment so quick pages do not flash it.
            '.rr-reader__leaf[data-wait]::before{content:attr(data-wait);position:absolute;z-index:3;left:0;right:0;top:4rem;padding:0 1rem;text-align:center;font-size:1rem;line-height:1.4;color:#444;animation:rr-wait .3s step-end;}',
            '@keyframes rr-wait{from{visibility:hidden;}to{visibility:visible;}}',
            // Slider preview: the page under the thumb, drawn when the drag rests.
            '.rr-reader__scrub{position:relative;}',
            '.rr-reader__peek{position:absolute;bottom:100%;left:0;z-index:5;width:132px;box-sizing:border-box;padding:6px;border:1px solid var(--rr-control-border,var(--rr-ink-soft,oklch(45% .02 60)));border-radius:3px;background:var(--rr-paper,oklch(97% .008 85));color:var(--rr-ink,oklch(25% .02 60));font-size:.82rem;line-height:1.3;text-align:center;pointer-events:none;box-shadow:0 2px 10px rgba(0,0,0,.25);}',
            '.rr-reader__peek[hidden]{display:none;}',
            '.rr-reader__peek canvas{display:block;width:118px;height:153px;margin:0 auto 4px;background:#fff;}',
            '.rr-reader__scrub{display:flex;align-items:center;gap:.75rem;margin:.5rem 0 0;}',
            '.rr-reader__scrub[hidden]{display:none;}',
            '.rr-reader__scrub-range{flex:1 1 auto;min-width:0;min-height:44px;margin:0;accent-color:var(--rr-ink,oklch(25% .02 60));cursor:pointer;}',
            '.rr-reader__scrub-out{flex:none;min-width:9ch;text-align:right;font-family:var(--rr-mono,ui-monospace,monospace);font-size:.82rem;color:var(--rr-ink-soft,oklch(45% .02 60));font-variant-numeric:tabular-nums;}',
            '.rr-reader__pageinfo{display:inline-flex;align-items:center;gap:.35rem;font-family:var(--rr-mono,ui-monospace,monospace);font-size:.82rem;color:var(--rr-ink-soft,oklch(45% .02 60));}',
            // Inputs use a `.rr-reader input.rr-reader__*` selector so the engine's
            // theming wins over host-theme input resets like Astra's
            // `input[type="text"|"search"]{background:...}` (specificity 0,0,1,1).
            '.rr-reader input.rr-reader__page-input{width:3.5rem;min-height:44px;text-align:center;border:1px solid var(--rr-control-border,var(--rr-ink-soft,oklch(45% .02 60)));border-radius:3px;padding:.25rem;background:var(--rr-paper-raised,oklch(99% .004 85));color:var(--rr-ink,oklch(25% .02 60));font-family:var(--rr-mono,ui-monospace,monospace);}',
            '.rr-reader__page-total{color:var(--rr-ink-soft,oklch(45% .02 60));}',
            '.rr-reader__poster{display:block;max-width:100%;max-height:100%;width:auto;height:auto;margin:0 auto;background:#fff;}',
            '.rr-reader__stage.has-poster .rr-reader__pagebox{display:none;}',
            // `safe center` keeps a zoomed page that is wider than the stage
            // scrollable from its left edge (plain `center` cuts that side off);
            // browsers without it keep `center`.
            '.rr-reader__stage{max-height:80vh;overflow:auto;display:flex;justify-content:center;justify-content:safe center;background:var(--rr-paper-raised,oklch(99% .004 85));border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:3px;padding:.5rem;}',
            // Where a spread fits, the stage is as tall as the viewport less the
            // toolbar and search bar above it (--rr-stage-chrome, a site may
            // retune it), so the pages fit to a known height, as BookReader's
            // book fills the window. Before 0.9.0 the stage only had a max-height
            // and the fit read whatever height the last page left behind, so a
            // small first render kept every later page small.
            '@media (min-width:760px){.rr-reader__stage{height:max(22rem,calc(100vh - var(--rr-stage-chrome,10rem)));max-height:none;scrollbar-gutter:stable;}}',
            '.rr-reader__canvas{max-width:100%;height:auto;box-shadow:0 1px 8px rgba(0,0,0,.18);background:#fff;}',
            '.rr-reader__status{margin:0;color:var(--rr-ink-soft,oklch(45% .02 60));font-size:.92rem;}',
            // --- text layer (selectable, over canvas) ---
            '.rr-reader__pagebox{position:relative;margin:0 auto;flex:0 0 auto;}',
            '.rr-reader__textlayer{position:absolute;left:0;top:0;right:0;bottom:0;overflow:hidden;line-height:1;text-align:initial;transform-origin:0 0;z-index:2;--min-font-size:1;--text-scale-factor:calc(var(--total-scale-factor) * var(--min-font-size));--min-font-size-inv:calc(1 / var(--min-font-size));}',
            '.rr-reader__textlayer span,.rr-reader__textlayer br{color:transparent;position:absolute;white-space:pre;cursor:text;transform-origin:0% 0%;}',
            // pdf.js 4 and later leave the size and stretch of each word to the page's CSS.
            '.rr-reader__textlayer span{--font-height:0;--scale-x:1;--rotate:0deg;font-size:calc(var(--text-scale-factor) * var(--font-height));transform:rotate(var(--rotate)) scaleX(var(--scale-x)) scale(var(--min-font-size-inv));}',
            '.rr-reader__textlayer .rr-tl-hit{background:rgba(255,205,0,.45);border-radius:2px;}',
            // A turned page's words turn with it: pdf.js lays them out upright and names the turn.
            '.rr-reader__textlayer[data-main-rotation="90"]{transform:rotate(90deg) translateY(-100%);}',
            '.rr-reader__textlayer[data-main-rotation="180"]{transform:rotate(180deg) translate(-100%,-100%);}',
            '.rr-reader__textlayer[data-main-rotation="270"]{transform:rotate(270deg) translateX(-100%);}',
            '.rr-reader__textlayer ::selection{background:rgba(40,110,255,.30);}',
            // The block behind the spans that keeps a drag selecting (bindSelection).
            '.rr-reader__textlayer .rr-reader__textlayer-end{display:block;position:absolute;left:0;right:0;top:100%;bottom:0;z-index:-1;cursor:default;-webkit-user-select:none;user-select:none;}',
            '.rr-reader__textlayer .rr-reader__textlayer-end.is-active{top:0;}',
            // --- two-page book spread: facing leaves, tops aligned, center spine ---
            '.rr-reader__book{display:flex;justify-content:center;align-items:flex-start;gap:0;}',
            '.rr-reader__book .rr-reader__pagebox{margin:0;}',
            '.rr-reader__book .rr-reader__pagebox--left{margin-right:1px;}',
            '.rr-reader__book .rr-reader__pagebox--left::after,.rr-reader__book .rr-reader__pagebox--right::before{content:"";position:absolute;top:0;bottom:0;width:10px;z-index:3;pointer-events:none;}',
            '.rr-reader__book .rr-reader__pagebox--left::after{right:0;background:linear-gradient(to right,rgba(0,0,0,0),rgba(0,0,0,.18));}',
            '.rr-reader__book .rr-reader__pagebox--right::before{left:0;background:linear-gradient(to left,rgba(0,0,0,0),rgba(0,0,0,.18));}',
            // --- in-document search affordance ---
            '.rr-reader__find{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.4rem 0;}',
            '.rr-reader input.rr-reader__find-input{flex:1 1 12rem;min-width:8rem;min-height:44px;padding:.35rem .5rem;font:inherit;border:1px solid var(--rr-control-border,var(--rr-ink-soft,oklch(45% .02 60)));border-radius:3px;background:var(--rr-paper-raised,oklch(99% .004 85));color:var(--rr-ink,oklch(25% .02 60));}',
            '.rr-reader input.rr-reader__find-input::placeholder{color:var(--rr-ink-soft,oklch(45% .02 60));opacity:1;}',
            '.rr-reader__find-count{font-size:.85em;opacity:.8;min-width:6rem;}',
            '.rr-reader__find-results{list-style:none;margin:.25rem 0 0;padding:0;max-height:14rem;overflow:auto;border-top:1px solid rgba(127,127,127,.3);}',
            '.rr-reader__find-results li{margin:0;}',
            '.rr-reader__find-hit{display:block;width:100%;text-align:left;background:none;border:0;border-bottom:1px solid rgba(127,127,127,.15);padding:.45rem .3rem;font:inherit;cursor:pointer;color:inherit;}',
            '.rr-reader__find-hit:hover,.rr-reader__find-hit:focus{background:rgba(127,127,127,.12);}',
            '.rr-reader__find-hit b{display:block;font-size:.8em;opacity:.75;margin-bottom:.15rem;}',
            // Opaque, with its own ink: a translucent mark over inherited text failed
            // contrast on dark consumers (site-b.example, 0.4.0 live check).
            '.rr-reader__find-hit mark{background:var(--rr-mark,#ffd84d);color:var(--rr-mark-ink,#1b1b1b);}',
            // --- per-hit "Cite" affordance and the citation panel it fills ---
            '.rr-reader__find-row{display:flex;align-items:stretch;gap:.25rem;border-bottom:1px solid rgba(127,127,127,.15);}',
            '.rr-reader__find-row .rr-reader__find-hit{border-bottom:0;flex:1 1 auto;min-width:0;}',
            '.rr-reader__find-cite{flex:0 0 auto;align-self:center;min-height:44px;min-width:44px;background:none;border:1px solid var(--rr-control-border,var(--rr-ink-soft,oklch(45% .02 60)));border-radius:3px;padding:.25rem .6rem;margin-right:.3rem;font:inherit;font-size:.82em;cursor:pointer;color:inherit;}',
            '.rr-reader__find-cite:hover{background:rgba(127,127,127,.15);}',
            '.rr-reader__cite{margin:0;padding:.6rem .7rem;border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:4px;background:var(--rr-paper-raised,oklch(99% .004 85));}',
            '.rr-reader__cite[hidden]{display:none;}',
            '.rr-reader__cite-head{display:flex;align-items:center;justify-content:space-between;gap:.5rem;margin-bottom:.4rem;}',
            '.rr-reader__cite-title{font-size:.9em;font-weight:600;margin:0;}',
            '.rr-reader__cite-quote{margin:0 0 .5rem;padding:.4rem .6rem;border-left:3px solid var(--rr-ink-soft,oklch(45% .02 60));font-size:.9em;white-space:pre-wrap;overflow-wrap:anywhere;}',
            '.rr-reader__cite-ref{margin:0 0 .45rem;font-size:.86em;line-height:1.5;overflow-wrap:anywhere;}',
            '.rr-reader__cite-note{margin:0 0 .45rem;font-size:.86em;line-height:1.5;font-style:italic;}',
            '.rr-reader__cite-note[hidden]{display:none;}',
            '.rr-reader__cite-prov{margin:0;font-size:.8em;color:var(--rr-ink-soft,oklch(45% .02 60));line-height:1.5;}',
            '.rr-reader__cite-prov code{font-size:.95em;overflow-wrap:anywhere;}',
            '.rr-reader__cite-actions{display:flex;gap:.5rem;flex-wrap:wrap;margin-bottom:.45rem;}',
            '.rr-reader__sr-only{position:absolute!important;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0;}',
            '.rr-reader__fallback-link{color:inherit;text-decoration:underline;}',
            '@media (prefers-reduced-motion:reduce){.rr-reader__btn{transition:none;}}',
            // Phones (0.11.0): the controls sit on two rows at most. Prev, the
            // page field, Next and zoom stay on the first; the search field
            // folds behind "Search" and Cite / Enlarge / Fullscreen behind
            // "More". Both new buttons exist only here. A "More" that would
            // hold one button is not drawn: that button shows itself (0.12.3).
            '.rr-reader__more-btn{display:none;}',
            '@media (max-width:759px){.rr-reader__stage{max-height:62vh;padding:.25rem;}',
            '.rr-reader__toolbar{gap:.25rem;}',
            '.rr-reader__toolbar .rr-reader__btn{padding:.5rem .3rem;font-size:.75rem;}',
            '.rr-reader__toolbar .rr-reader__btn--zoom{padding:.5rem;}',
            '.rr-reader__pageinfo{gap:.15rem;font-size:.75rem;}',
            '.rr-reader input.rr-reader__page-input{width:44px;box-sizing:border-box;padding:.25rem 0;}',
            '.rr-reader__more-btn{display:inline-flex;}',
            '.rr-reader__group{gap:.25rem;}.rr-reader__group+.rr-reader__group{padding-left:0;border-left:0;}.rr-reader__btn{gap:.25rem;}.rr-reader__icon{width:1.1rem;height:1.1rem;}',
            '.rr-reader__bar{padding:.25rem .4rem .4rem;}.rr-reader__bar .rr-reader__toolbar{justify-content:center;}',
            '.rr-reader__more-item{display:none;}',
            '.rr-reader--more-open .rr-reader__more-item{display:inline-flex;}',
            '.rr-reader__btn--fullscreen.rr-reader__more-item{display:none;}',
            '.rr-reader__bar{position:relative;}.rr-reader__share{position:static;}.rr-reader__share-pop{right:.4rem;}',
            '.rr-reader__scrub-out{display:none;}}',
            // --- lightbox + fullscreen support ---
            '.rr-reader--lightbox,.rr-reader:fullscreen{position:fixed!important;top:0!important;left:0!important;right:0!important;bottom:0!important;z-index:99999!important;background:var(--rr-paper,oklch(97% .008 85))!important;padding:.5rem!important;display:flex!important;flex-direction:column!important;gap:.4rem!important;max-width:none!important;margin:0!important;border:0!important;border-radius:0!important;}',
            '.rr-reader--lightbox .rr-reader__stage,.rr-reader:fullscreen .rr-reader__stage{flex:1 1 auto!important;max-height:none!important;height:100%!important;}',
            // A phone's page is already as wide as the screen: enlarged must not be narrower.
            '@media (max-width:759px){.rr-reader--lightbox,.rr-reader:fullscreen{padding-inline:0!important;}.rr-reader--lightbox .rr-reader__stage,.rr-reader:fullscreen .rr-reader__stage{padding-inline:0!important;border-inline:0!important;}}',
            // Enlarged means a bigger page: what is not the page gets out of the way.
            // The status line stays for screen readers (the page field shows the
            // number), and where there is room the slider and buttons share one row.
            '.rr-reader--lightbox>.rr-reader__status,.rr-reader:fullscreen>.rr-reader__status{position:absolute!important;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;}',
            '@media (min-width:1100px){.rr-reader--lightbox .rr-reader__bar,.rr-reader:fullscreen .rr-reader__bar{display:flex;align-items:center;gap:1rem;padding:.2rem .75rem;}',
            '.rr-reader--lightbox .rr-reader__scrub,.rr-reader:fullscreen .rr-reader__scrub{flex:1 1 0;min-width:0;margin:0;}',
            '.rr-reader--lightbox .rr-reader__bar .rr-reader__toolbar,.rr-reader:fullscreen .rr-reader__bar .rr-reader__toolbar{flex:0 0 auto;flex-wrap:nowrap;margin-left:auto;}}',
            // --- the page's text beside the page (0.15.0); on a phone, in its place ---
            '.rr-reader__text-pane{box-sizing:border-box;min-width:0;overflow:auto;padding:.75rem 1rem;border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:3px;background:var(--rr-paper-raised,oklch(99% .004 85));color:var(--rr-ink,oklch(25% .02 60));}',
            '.rr-reader__text-pane[hidden]{display:none;}',
            '.rr-reader__text-pane:focus-visible{outline:2px solid var(--rr-focus,oklch(48% .13 25));outline-offset:2px;}',
            '.rr-reader__text-from{margin:0 0 .75rem;padding:0 0 .6rem;border-bottom:1px solid var(--rr-rule,oklch(85% .012 80));font-size:.9rem;line-height:1.4;color:var(--rr-ink-soft,oklch(45% .02 60));}',
            '.rr-reader__text-body{white-space:pre-wrap;overflow-wrap:anywhere;font-size:1rem;line-height:1.6;}',
            '.rr-reader__text-body mark{background:var(--rr-mark,#ffd84d);color:var(--rr-mark-ink,#1b1b1b);}',
            '@media (max-width:759px){.rr-reader--text-open .rr-reader__stage{display:none!important;}.rr-reader__text-pane{height:62vh;}',
            '.rr-reader--lightbox .rr-reader__text-pane,.rr-reader:fullscreen .rr-reader__text-pane{flex:1 1 auto;height:auto;min-height:0;}}',
            '@media (min-width:760px){.rr-reader.rr-reader--text-open.rr-reader--mounted:not(.rr-reader--lightbox):not(:fullscreen){grid-template-columns:minmax(0,1fr) minmax(0,1fr);}',
            '.rr-reader.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>*{grid-column:1/-1;grid-row:auto;}',
            '.rr-reader.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>.rr-reader__panel{max-height:40vh;overflow:auto;}',
            '.rr-reader.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>.rr-reader__stage{grid-column:1;}',
            '.rr-reader.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>.rr-reader__text-pane{grid-column:2;height:0;min-height:100%;}',
            // Enlarged: the page and its text take the height the rest leaves.
            '.rr-reader--text-open.rr-reader--lightbox,.rr-reader--text-open.rr-reader:fullscreen{display:grid!important;grid-template-columns:minmax(0,1fr) minmax(0,1fr);grid-template-rows:auto auto minmax(0,1fr) auto;row-gap:0!important;}',
            '.rr-reader--lightbox.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>.rr-reader__panel,.rr-reader--text-open.rr-reader--mounted:fullscreen:not(.x):not(.y)>.rr-reader__panel{grid-row:1;margin-bottom:.4rem;}',
            '.rr-reader--lightbox.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>.rr-reader__cite,.rr-reader--text-open.rr-reader--mounted:fullscreen:not(.x):not(.y)>.rr-reader__cite{grid-row:2;margin-bottom:.4rem;}',
            '.rr-reader--lightbox.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>.rr-reader__stage,.rr-reader--lightbox.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>.rr-reader__text-pane,.rr-reader--text-open.rr-reader--mounted:fullscreen:not(.x):not(.y)>.rr-reader__stage,.rr-reader--text-open.rr-reader--mounted:fullscreen:not(.x):not(.y)>.rr-reader__text-pane{grid-row:3;box-sizing:border-box;}',
            '.rr-reader--lightbox.rr-reader--text-open.rr-reader--mounted:not(.x):not(.y)>.rr-reader__bar,.rr-reader--text-open.rr-reader--mounted:fullscreen:not(.x):not(.y)>.rr-reader__bar{grid-row:4;margin-top:.4rem;}}',
            // Seven 44px tools fit a 320px phone without the gaps between them.
            '@media (max-width:359px){.rr-reader__bar{padding:.25rem .1rem .4rem;}.rr-reader__group{gap:0;}}',
            '.rr-reader__btn--fullscreen{display:none;}',
            '.rr-reader--lightbox .rr-reader__btn--fullscreen,.rr-reader:fullscreen .rr-reader__btn--fullscreen{display:inline-flex;}',
            // In the enlarged reader the menu is not needed: its items show.
            // The narrowest phones have no room for Rotate on the first row: it waits behind More.
            '@media (max-width:374px){.rr-reader:not(.rr-reader--more-open):not(.rr-reader--lightbox):not(:fullscreen) .rr-reader__more-narrow{display:none;}}',
            '@media (max-width:759px){.rr-reader--lightbox .rr-reader__more-item,.rr-reader:fullscreen .rr-reader__more-item{display:inline-flex;}.rr-reader--lightbox .rr-reader__more-btn,.rr-reader:fullscreen .rr-reader__more-btn{display:none;}}'
        ].join('');
        var style = document.createElement('style');
        style.id = 'rr-reader-pdf-css';
        style.textContent = css;
        document.head.appendChild(style);
    }

    // Append `text` to `parent`, wrapping each occurrence of a search term in
    // <mark>. Works on the raw snippet and builds text nodes, so a term like
    // "amp" can never match inside an HTML entity and nothing is parsed as markup.
    function appendHighlighted(parent, text, terms) {
        text = String(text == null ? '' : text);
        if (!terms.length) { parent.appendChild(document.createTextNode(text)); return; }
        var esc = terms.map(function (t) { return t.replace(/[-\/\\^$*+?.()|[\]{}]/g, '\\$&'); });
        var re = new RegExp(esc.join('|'), 'gi');
        var last = 0;
        var m;
        while ((m = re.exec(text)) !== null) {
            if (m[0] === '') { re.lastIndex++; continue; }
            if (m.index > last) { parent.appendChild(document.createTextNode(text.slice(last, m.index))); }
            var mark = document.createElement('mark');
            mark.textContent = m[0];
            parent.appendChild(mark);
            last = m.index + m[0].length;
        }
        if (last < text.length) { parent.appendChild(document.createTextNode(text.slice(last))); }
    }

    // Lowercase alnum terms >= 3 chars, mirroring the server's search tokenizer.
    function queryTerms(q) {
        return String(q || '').toLowerCase().split(/[^a-z0-9]+/).filter(function (t) { return t.length >= 3; });
    }

    function pageFromHash() {
        var m = /(?:^|#)page-(\d+)/.exec(window.location.hash || '');
        return m ? parseInt(m[1], 10) : 0;
    }

    function mount(container, ctx) {
        injectStylesOnce();
        var config = ctx.config || {};
        var R = window.RRReader;
        var slug = container.getAttribute('data-slug') || '';
        var docSearchUrl = config.docSearchUrl || '';
        var passageUrl = config.passageUrl || '';
        // Static mode: the document's page texts as a file (roomkit writes
        // <slug>/pages.json). Searched in the browser, so no search route is
        // needed; it wins over docSearchUrl because it is set per document.
        var pagesUrl = container.getAttribute('data-pages-url') || '';
        // data-features is a token list; absent means the defaults below.
        // spread and search default on; lightbox and fullscreen opt in. Cite is
        // governed by whether the site wired a passage route, not by this list
        // (existing templates predate the token), and is opted out with
        // "no-cite".
        var f = R.features(container);
        var features = {
            spread: f ? !!f.spread : true,
            search: f ? !!f.search : true,
            cite: !(f && f['no-cite']),
            lightbox: f ? !!f.lightbox : false,
            fullscreen: f ? !!f.fullscreen : false,
            // spread-pairing=record (default): (1,2)(3,4), so a letter never opens
            // on a half-empty spread. spread-pairing=book: page 1 alone, then (2,3).
            bookPairing: !!(f && f['spread-pairing=book']),
            // The page slider under the pages (archive.org's BookReader has one):
            // on by default, off with "no-scrubber". It shows from 3 pages up.
            scrubber: !(f && f['no-scrubber']),
            // Scroll view (pages one under another): on, off with "no-scroll".
            scroll: !(f && f['no-scroll']),
            // Open in the scroll view under 760px until the visitor picks a view: opt in
            // with "scroll-phone".
            scrollPhone: !!(f && f['scroll-phone'] && !f['no-scroll']),
            // Turn the page on screen a quarter at a time (sideways scans, photos): off with "no-rotate".
            rotate: !(f && f['no-rotate']),
            // Brightness, contrast, invert, grayscale for the page on screen: off with "no-adjust".
            adjust: !(f && f['no-adjust']),
            // Text beside the page (under 760px: instead of it), from the same page texts the
            // search uses. Starts closed. Off with "no-text-view".
            text: !(f && f['no-text-view']) && !!container.getAttribute('data-pages-url'),
            // Download menu: the site's files (data-downloads), the text, this page as a picture.
            // Shown only where the site lists its files. Off with "no-download".
            download: !(f && f['no-download']) && !!container.getAttribute('data-downloads'),
            // Share menu in the bar; needs somewhere to copy to. Off with "no-share".
            share: !(f && f['no-share']) && R.canCopy()
        };
        var searchOn = features.search && !!slug && (!!pagesUrl || !!docSearchUrl);
        // Citations are resolved server-side (passage route), so the engine only
        // offers them where the site wired that route. In static mode a page's
        // own citation can ship in pages.json (`cite`, the site's page-scoped
        // citation): "Cite page" then shows it with no request, and a passage
        // that cannot be resolved falls back to it.
        var citeOn = features.cite && !!passageUrl && !!slug;
        var CITE_TIMEOUT_MS = config.citeTimeoutMs || 8000;  // a slow route gives way to the page citation
        var copyOn = R.canCopy();

        while (container.firstChild) { container.removeChild(container.firstChild); }
        container.classList.add('rr-reader--pdf');
        container.classList.add('rr-reader--mounted');

        var toolbar = el('div', 'rr-reader__toolbar', { role: 'toolbar', 'aria-label': 'Document controls' });
        var prev = el('button', 'rr-reader__btn rr-reader__btn--turn', { type: 'button', 'aria-label': 'Previous page', title: 'Previous page (Left arrow)' });
        face(prev, 'prev', 'Prev'); prev.disabled = true;
        var pageWrap = el('span', 'rr-reader__pageinfo');
        var pageInput = el('input', 'rr-reader__page-input', { type: 'text', inputmode: 'numeric', 'aria-label': 'Go to page', value: '1' });
        var pageTotal = el('span', 'rr-reader__page-total'); pageTotal.textContent = '/ –';
        pageWrap.appendChild(pageInput); pageWrap.appendChild(pageTotal);
        var next = el('button', 'rr-reader__btn rr-reader__btn--turn', { type: 'button', 'aria-label': 'Next page', title: 'Next page (Right arrow)' });
        face(next, 'next', 'Next'); next.appendChild(next.firstChild); next.disabled = true;
        var zoomOut = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--zoom', { type: 'button', 'aria-label': 'Zoom out' });
        face(zoomOut, 'minus'); zoomOut.title = 'Zoom out (-)';
        var zoomIn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--zoom', { type: 'button', 'aria-label': 'Zoom in' });
        face(zoomIn, 'plus'); zoomIn.title = 'Zoom in (+)';

        // Chapters: named starting pages the site gives for a long record
        // (data-chapters, JSON [{page, title}] in page order), as a list of buttons
        // with the one being read marked.
        var chapters = [];
        try { chapters = JSON.parse(container.getAttribute('data-chapters') || '[]'); } catch (e) { chapters = []; }
        if (!Array.isArray(chapters)) { chapters = []; }
        chapters = chapters.filter(function (c) { return c && c.page >= 1 && c.title; });
        var chapterRow = null, chapterBtns = [];
        if (chapters.length) {
            chapterRow = el('div', 'rr-reader__chapters', { role: 'group', 'aria-label': 'Chapters' });
            var chapterTitle = el('p', 'rr-reader__sect-title'); chapterTitle.textContent = 'Chapters';
            var chapterList = el('ol', '');
            chapters.forEach(function (c) {
                var li = el('li', ''), b = el('button', 'rr-reader__chapter', { type: 'button' });
                var name = el('span', ''), at = el('span', 'rr-reader__chapter-page');
                name.textContent = c.title; at.textContent = 'p. ' + c.page;
                b.appendChild(name); b.appendChild(at);
                b.addEventListener('click', function () { go(c.page); });
                li.appendChild(b); chapterList.appendChild(li); chapterBtns.push(b);
            });
            chapterRow.appendChild(chapterTitle); chapterRow.appendChild(chapterList);
        }

        var turnGroup = el('div', 'rr-reader__group'), viewGroup = el('div', 'rr-reader__group'), toolGroup = el('div', 'rr-reader__group');
        turnGroup.appendChild(prev); turnGroup.appendChild(pageWrap); turnGroup.appendChild(next);
        var zoomGroup = el('div', 'rr-reader__group');
        zoomGroup.appendChild(zoomOut); zoomGroup.appendChild(zoomIn);
        toolbar.appendChild(turnGroup); toolbar.appendChild(zoomGroup);

        // Two-page (book spread) toggle. Hidden on narrow viewports (forced single).
        var viewBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--view', { type: 'button', 'aria-label': 'Two-page view', title: 'Two pages', 'aria-pressed': 'false' });
        face(viewBtn, 'spread', 'Two-page');
        if (features.spread) {
            viewGroup.appendChild(viewBtn);
        }
        // Scroll view: the pages one under another, on every screen size.
        var scrollBtn = null;
        if (features.scroll) {
            scrollBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--scroll', { type: 'button', 'aria-label': 'Scroll view', title: 'Scroll', 'aria-pressed': 'false' });
            face(scrollBtn, 'scroll', 'Scroll');
            viewGroup.appendChild(scrollBtn);
        }
        var rotateBtn = null;
        if (features.rotate) {
            rotateBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--rotate', { type: 'button', 'aria-label': 'Rotate page', title: 'Rotate (R)' });
            face(rotateBtn, 'rotate', 'Rotate');
            zoomGroup.appendChild(rotateBtn);   // beside zoom, where a phone has room on the first row
        }

        if (viewGroup.firstChild) { toolbar.appendChild(viewGroup); }

        // Page-scoped citing needs no text selection, so it works on image-only
        // scans too.
        var searchBtn = null, chapterBtn = null, adjustBtn = null, downloadBtn = null, shareBtn = null, sharePop = null, textBtn = null;
        var moreBtn = null;
        if (chapters.length) {
            chapterBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--chapters', { type: 'button', 'aria-label': 'Chapters', title: 'Chapters', 'aria-expanded': 'false' });
            face(chapterBtn, 'list', 'Chapters');
            toolGroup.appendChild(chapterBtn);
        }
        if (searchOn) {
            searchBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__search-btn', { type: 'button', 'aria-label': 'Search in document', title: 'Search', 'aria-expanded': 'false' });
            face(searchBtn, 'search', 'Search');
            toolGroup.appendChild(searchBtn);
        }
        if (features.text) {
            textBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--text', { type: 'button', 'aria-label': 'Page text', title: 'Page text', 'aria-pressed': 'false' });
            face(textBtn, 'text', 'Text');
            toolGroup.appendChild(textBtn);
        }
        if (features.adjust) {
            adjustBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--adjust', { type: 'button', 'aria-label': 'Visual adjustments', title: 'Visual adjustments', 'aria-expanded': 'false' });
            face(adjustBtn, 'adjust', 'Adjust');
            toolGroup.appendChild(adjustBtn);
        }
        if (features.download) {
            downloadBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--download', { type: 'button', 'aria-label': 'Download', title: 'Download', 'aria-expanded': 'false' });
            face(downloadBtn, 'download', 'Download');
            toolGroup.appendChild(downloadBtn);
        }
        if (features.share) {
            var shareWrap = el('div', 'rr-reader__share');
            shareBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--share', { type: 'button', 'aria-label': 'Share', title: 'Share', 'aria-expanded': 'false' });
            face(shareBtn, 'share', 'Share');
            sharePop = el('div', 'rr-reader__share-pop', { role: 'group', 'aria-label': 'Share this record', hidden: 'hidden', id: 'rr-share-' + (slug || 'doc') });
            shareBtn.setAttribute('aria-controls', sharePop.id);
            shareWrap.appendChild(shareBtn); shareWrap.appendChild(sharePop);
            toolGroup.appendChild(shareWrap);
        }
        // What "More" would hold on a phone: Cite page and Enlarge (Fullscreen
        // shows only in the enlarged reader, where the menu is not drawn). With
        // one of them, a menu is a tap more for nothing: the button shows itself.
        var moreItem = (citeOn && features.lightbox) ? ' rr-reader__more-item' : '';
        if (moreItem) {
            moreBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__more-btn', { type: 'button', 'aria-label': 'More controls', title: 'More', 'aria-expanded': 'false' });
            face(moreBtn, 'more', 'More');
            if (rotateBtn) { rotateBtn.className += ' rr-reader__more-narrow'; }
            toolGroup.appendChild(moreBtn);
        }

        var citeBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--cite' + moreItem, { type: 'button', 'aria-label': 'Cite the current page', title: 'Cite this page' });
        face(citeBtn, 'cite', 'Cite page');
        if (citeOn) { toolGroup.appendChild(citeBtn); }

        var enlargeBtn = null;
        var fullscreenBtn = null;

        if (features.lightbox) {
            enlargeBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--enlarge' + moreItem, { type: 'button', 'aria-label': 'Enlarge reader', title: 'Enlarge' });
            face(enlargeBtn, 'enlarge', 'Enlarge');
            toolGroup.appendChild(enlargeBtn);

            if (features.fullscreen) {
                var canFS = !!(container.requestFullscreen || container.webkitRequestFullscreen || container.mozRequestFullScreen || container.msRequestFullscreen);
                if (canFS) {
                    fullscreenBtn = el('button', 'rr-reader__btn rr-reader__btn--tool rr-reader__btn--fullscreen' + moreItem, { type: 'button', 'aria-label': 'Fullscreen mode', title: 'Fullscreen' });
                    face(fullscreenBtn, 'full', 'Fullscreen');
                    toolGroup.appendChild(fullscreenBtn);
                }
            }
        }

        if (toolGroup.firstChild) { toolbar.appendChild(toolGroup); }

        // In-document search bar (server-backed; works on image-only scans).
        var find = el('div', 'rr-reader__find', { role: 'search' });
        var findInput = el('input', 'rr-reader__find-input', { type: 'search', 'aria-label': 'Search within this document', placeholder: 'Search within this document…' });
        var findPrev = el('button', 'rr-reader__btn', { type: 'button', 'aria-label': 'Previous match' }); face(findPrev, 'prev'); findPrev.disabled = true;
        var findNext = el('button', 'rr-reader__btn', { type: 'button', 'aria-label': 'Next match' }); face(findNext, 'next'); findNext.disabled = true;
        var findCount = el('span', 'rr-reader__find-count', { role: 'status', 'aria-live': 'polite' });
        find.appendChild(findInput); find.appendChild(findPrev); find.appendChild(findNext); find.appendChild(findCount);
        var findResults = el('ul', 'rr-reader__find-results', { 'aria-label': 'Search results in this document' });

        // Citation panel. Server-rendered strings only: the reference text, the
        // quoted span and the durable key all come back from the passage route,
        // so the reader never composes a citation of its own.
        var citePanel = el('section', 'rr-reader__cite', { 'aria-labelledby': '', tabindex: '-1', hidden: 'hidden' });
        var citeHead = el('div', 'rr-reader__cite-head');
        var citeTitle = el('h3', 'rr-reader__cite-title');
        citeTitle.id = 'rr-cite-title-' + Math.random().toString(36).slice(2, 9);
        citePanel.setAttribute('aria-labelledby', citeTitle.id);
        var citeClose = el('button', 'rr-reader__find-cite', { type: 'button', 'aria-label': 'Close citation' });
        citeClose.textContent = 'Close';
        citeHead.appendChild(citeTitle); citeHead.appendChild(citeClose);
        var citeQuote = el('blockquote', 'rr-reader__cite-quote', { hidden: 'hidden' });
        var citeRef = el('p', 'rr-reader__cite-ref');
        var citeNote = el('p', 'rr-reader__cite-note', { hidden: 'hidden' });
        var citeActions = el('div', 'rr-reader__cite-actions');
        var citeCopy = el('button', 'rr-reader__find-cite', { type: 'button', hidden: 'hidden' });
        citeCopy.textContent = 'Copy citation';
        var citeCopyQuote = el('button', 'rr-reader__find-cite', { type: 'button', hidden: 'hidden' });
        citeCopyQuote.textContent = 'Copy quote';
        var citeProv = el('p', 'rr-reader__cite-prov');
        var citeLive = el('span', 'rr-reader__sr-only', { role: 'status', 'aria-live': 'polite' });
        citeActions.appendChild(citeCopy); citeActions.appendChild(citeCopyQuote);
        citePanel.appendChild(citeHead); citePanel.appendChild(citeNote); citePanel.appendChild(citeQuote);
        citePanel.appendChild(citeRef); citePanel.appendChild(citeActions);
        citePanel.appendChild(citeProv); citePanel.appendChild(citeLive);

        var stage = el('div', 'rr-reader__stage', { tabindex: '0', role: 'document', 'aria-label': 'Document pages' });

        // Page slider. Dragging only moves the number beside it; the page is
        // drawn when the thumb is let go (or per arrow key), so a sweep across
        // 900 pages asks pdf.js for one page, not every page it passed.
        var scrub = el('div', 'rr-reader__scrub', { hidden: 'hidden' });
        var scrubRange = el('input', 'rr-reader__scrub-range', { type: 'range', min: '1', max: '1', step: '1', value: '1', 'aria-label': 'Page slider' });
        var scrubOut = el('span', 'rr-reader__scrub-out', { 'aria-hidden': 'true' });
        var track = el('div', 'rr-reader__track');
        track.appendChild(scrubRange); scrub.appendChild(track); scrub.appendChild(scrubOut);
        var peek = el('div', 'rr-reader__peek', { hidden: 'hidden', 'aria-hidden': 'true' });
        var peekCanvas = el('canvas', ''), peekText = el('div', '');
        peek.appendChild(peekCanvas); peek.appendChild(peekText); scrub.appendChild(peek);
        var peekTimer = null, peekSeq = 0, peekTask = null;
        function scrubText(n) { return 'Page ' + n + ' of ' + (pdfDoc ? pdfDoc.numPages : '–'); }
        var status = el('p', 'rr-reader__status', { 'data-reader-status': '', role: 'status', 'aria-live': 'polite' });
        status.textContent = R.msg('loading', 'Loading PDF…');

        // Chapters and search sit in a drawer that starts closed, so the page has
        // the room. The bar's Chapters and Search buttons open it.
        var panel = el('div', 'rr-reader__panel', { id: 'rr-panel-' + (slug || 'doc'), hidden: 'hidden' });
        function section(nodes) {
            var d = el('div', 'rr-reader__sect', { hidden: 'hidden' });
            nodes.forEach(function (n) { d.appendChild(n); });
            panel.appendChild(d);
            return d;
        }
        var chapterSect = chapterRow ? section([chapterRow]) : null;
        var findSect = searchOn ? section([find, findResults]) : null;
        var adjustSect = null, downloadSect = null, downloadFirst = null;
        // Visual adjustments: how the page looks on this screen, for faint scans and
        // tired eyes. A CSS filter on the drawn page; the file, its text, citations
        // and downloads are untouched, and nothing is remembered for the next visit.
        var adjustFirst = null;
        if (features.adjust) {
            var adj = el('fieldset', 'rr-reader__adjust');
            var adjTitle = el('legend', ''); adj.appendChild(adjTitle);
            var dials = [];
            var refilter = function () {
                var parts = [], on = 0;
                dials.forEach(function (d) {
                    var v = d.input.type === 'checkbox' ? (d.input.checked ? 100 : 0) : +d.input.value;
                    if (d.out) { d.out.textContent = v + '%'; }
                    if (v !== d.rest) { on++; parts.push(d.fn + '(' + v + '%)'); }
                });
                adjTitle.textContent = 'Visual adjustments (' + on + ' active)';
                adjReset.disabled = !on;
                adjustBtn.classList.toggle('is-active', on > 0);
                adjustBtn.title = 'Visual adjustments' + (on ? ' (' + on + ' active)' : '');
                container.style.setProperty('--rr-adjust', parts.join(' ') || 'none');
            };
            [['Brightness', 'brightness', 50, 150, 100], ['Contrast', 'contrast', 50, 200, 100],
                ['Invert colors', 'invert', null, null, 0], ['Grayscale', 'grayscale', null, null, 0]].forEach(function (d) {
                var row = el('label', 'rr-reader__dial'), name = el('span', ''), out = null;
                name.textContent = d[0];
                var input = el('input', '', d[2] === null ? { type: 'checkbox' }
                    : { type: 'range', min: String(d[2]), max: String(d[3]), step: '5', value: String(d[4]) });
                if (d[2] === null) { row.appendChild(input); row.appendChild(name); }
                else { out = el('span', 'rr-reader__dial-out', { 'aria-hidden': 'true' }); row.appendChild(name); row.appendChild(input); row.appendChild(out); }
                input.addEventListener('input', function () { refilter(); });
                dials.push({ input: input, fn: d[1], rest: d[4], out: out });
                adj.appendChild(row);
            });
            var adjReset = el('button', 'rr-reader__find-cite', { type: 'button' });
            adjReset.textContent = 'Reset';
            adjReset.addEventListener('click', function () {
                dials.forEach(function (d) { if (d.input.type === 'checkbox') { d.input.checked = false; } else { d.input.value = String(d.rest); } });
                refilter(); adjustFirst.focus();
            });
            var adjNote = el('p', 'rr-reader__adjust-note');
            adjNote.textContent = 'This changes only what you see here. The file stays as it is.';
            adj.appendChild(adjReset); adj.appendChild(adjNote);
            adjustFirst = dials[0].input;
            refilter();
            adjustSect = section([adj]);
        }
        // Downloads. The site's own files come first, as it lists them. The text is
        // put together here from the page texts the search already uses, and says in
        // its first lines that it is machine-read and not the record.
        if (features.download) {
            var files = [];
            try { files = JSON.parse(container.getAttribute('data-downloads')); } catch (e) { files = []; }
            if (!Array.isArray(files)) { files = []; }
            var dl = el('div', 'rr-reader__downloads', { role: 'group', 'aria-label': 'Download' });
            var dlTitle = el('p', 'rr-reader__sect-title'); dlTitle.textContent = 'Download'; dl.appendChild(dlTitle);
            var dlSaid = el('p', 'rr-reader__adjust-note', { role: 'status', 'aria-live': 'polite' });
            var dlRow = function (node, label, note) {
                var a = el('span', ''), b = el('span', 'rr-reader__dl-note');
                a.textContent = label; b.textContent = note || '';
                node.appendChild(a); if (note) { node.appendChild(b); }
                dl.appendChild(node);
                downloadFirst = downloadFirst || node;
            };
            var save = function (blob, name) {
                var a = el('a', '', { download: name }), u = URL.createObjectURL(blob);
                a.href = u; document.body.appendChild(a); a.click(); document.body.removeChild(a);
                setTimeout(function () { URL.revokeObjectURL(u); }, 10000);
            };
            files.forEach(function (d) {
                if (!d || !d.label || !/^(https?:\/\/|\/(?![\/\\]))/.test(d.url || '')) { return; }
                dlRow(el('a', 'rr-reader__dl', d.external ? { href: d.url, target: '_blank', rel: 'noopener' } : { href: d.url, download: '' }),
                    d.label + (d.external ? ' (opens in a new tab)' : ''), d.note);
            });
            if (pagesUrl) {
                var txt = el('button', 'rr-reader__dl', { type: 'button' });
                txt.addEventListener('click', function () {
                    dlSaid.textContent = 'Preparing the text…';
                    fetch(pagesUrl).then(function (x) { if (!x.ok) { throw new Error(x.status); } return x.json(); }).then(function (j) {
                        var head = (container.getAttribute('data-title') || slug) + '\n' + window.location.href.split('#')[0]
                            + '\nMachine-read text. It can contain errors. The PDF is the record.\n';
                        save(new Blob([head + j.pages.map(function (p) { return '\n--- Page ' + p.n + ' ---\n' + (p.text || ''); }).join('\n')], { type: 'text/plain;charset=utf-8' }), slug + '.txt');
                        dlSaid.textContent = 'Text saved.';
                    }).catch(function () { dlSaid.textContent = 'The text could not be loaded.'; });
                });
                dlRow(txt, 'Plain text', 'Machine-read, can contain errors. The PDF is the record.');
            }
            var pic = el('button', 'rr-reader__dl', { type: 'button' });
            pic.addEventListener('click', function () {
                if (!pdfDoc) { return; }
                var n = pageNum;
                dlSaid.textContent = 'Drawing page ' + n + '…';
                pdfDoc.getPage(n).then(function (page) {
                    var v = viewportOf(page, 2), c = el('canvas', '');
                    c.width = Math.floor(v.width); c.height = Math.floor(v.height);
                    return page.render({ canvasContext: c.getContext('2d'), viewport: v }).promise.then(function () {
                        c.toBlob(function (b) {
                            if (!b) { dlSaid.textContent = 'This page could not be saved as a picture.'; return; }
                            save(b, slug + '-page-' + n + '.png'); dlSaid.textContent = 'Page ' + n + ' saved.';
                        }, 'image/png');
                    });
                }).catch(function () { dlSaid.textContent = 'This page could not be saved as a picture.'; });
            });
            dlRow(pic, 'The page you are on', 'PNG picture');
            dl.appendChild(dlSaid);
            downloadSect = section([dl]);
        }
        if (panel.firstChild) { container.appendChild(panel); }
        if (citeOn) { container.appendChild(citePanel); }
        container.appendChild(stage);
        var textPane = null, textHead = null, textFrom = null, textBody = null, textSeq = 0;
        if (features.text) {
            textPane = el('section', 'rr-reader__text-pane', { id: 'rr-text-' + (slug || 'doc'), tabindex: '0', 'aria-label': 'Page text', hidden: 'hidden' });
            textHead = el('p', 'rr-reader__sect-title');
            textFrom = el('p', 'rr-reader__text-from');
            textBody = el('div', 'rr-reader__text-body');
            textPane.appendChild(textHead); textPane.appendChild(textFrom); textPane.appendChild(textBody);
            textBtn.setAttribute('aria-controls', textPane.id);
            container.appendChild(textPane);
        }
        // One bar under the page, as archive.org's BookReader has it: the slider,
        // then the controls as symbols.
        var bar = el('div', 'rr-reader__bar');
        if (features.scrubber) { bar.appendChild(scrub); }
        bar.appendChild(toolbar);
        container.appendChild(bar);
        container.appendChild(status);

        // Poster: a server-rendered image of page 1 (data-poster), shown at
        // once while pdf.js fetches what it needs. pdf.js reads every page's
        // entry in the file before it can draw page 1 (most of a 1.8 MB
        // record on site-b.example), so without this a slow link stares at
        // an empty box. Skipped for a #page-N deep link: it would show the
        // wrong page. Replaced by the real page once that has drawn.
        var poster = null;
        var posterUrl = container.getAttribute('data-poster') || '';
        if (posterUrl && pageFromHash() <= 1) {
            var docTitle = container.getAttribute('data-title') || '';
            poster = el('img', 'rr-reader__poster', {
                src: posterUrl,
                alt: 'Page 1' + (docTitle ? ' of ' + docTitle : '') + ', a preview image while the reader loads',
                decoding: 'async'
            });
            poster.addEventListener('error', dropPoster);
            stage.appendChild(poster);
            stage.classList.add('has-poster');
        }
        function dropPoster() {
            if (!poster) { return; }
            if (poster.parentNode) { poster.parentNode.removeChild(poster); }
            stage.classList.remove('has-poster');
            poster = null;
        }

        var pdfDoc = null;
        var pageNum = 1;            // the focused/anchor page; spread derived from it
        var zoomStep = 0;
        var rendering = false;
        var queued = false;
        var resizeTimer = null;
        var activeTerms = [];       // terms to highlight in the text layers
        var viewPref = readPref();  // 'single' | 'spread' (the visitor's choice) | null (default)
        var builtMode = null;       // mode the stage DOM is currently built for
        var slots = [];             // [{ pageBox, canvas, textLayer, textTask }]
        var hitWanted = false;      // a search result was just opened
        var paintedPages = '1';     // what the last paged render showed
        var shownPages = [1];       // page numbers currently painted (for controls)

        // search state
        var matches = [];           // [ page_number, ... ] in reading order
        var matchIdx = -1;
        var findTimer = null;
        var findCtrl = null;
        var findQuery = '';

        // citation state
        var citeCtrl = null;
        var citeSeq = 0;
        var loadTimer = null;

        var sayTimer = null;
        function setStatus(t) { window.clearTimeout(sayTimer); sayTimer = null; status.textContent = t; }
        // While pages scroll by, wait for the scrolling to rest: the status line is read
        // aloud, and a screen reader would say every page passed.
        function sayPageSoon() {
            window.clearTimeout(sayTimer);
            sayTimer = window.setTimeout(function () {
                if (pdfDoc) { setStatus('Page ' + pageNum + ' of ' + pdfDoc.numPages + turnText() + '.'); }
            }, 500);
        }
        function clampZoom(z) { return Math.max(-4, Math.min(6, z)); }

        // Effective mode: single when the spread is off or the viewport is too
        // narrow for it; otherwise the visitor's choice, and the spread when
        // they have not made one (BookReader's default). A site can make the
        // scroll view the narrow default ("scroll-phone").
        function effectiveMode() {
            // With the text open one page is shown at a time, so the two sides match.
            if (textOpen()) { return (viewPref === 'scroll' && features.scroll && window.innerWidth >= SPREAD_MIN_WIDTH) ? 'scroll' : 'single'; }
            if (viewPref === 'scroll' && features.scroll) { return 'scroll'; }
            // A one-page record has nothing to scroll to: it keeps the paged view.
            if (!viewPref && features.scrollPhone && window.innerWidth < SPREAD_MIN_WIDTH && pdfDoc && pdfDoc.numPages > 1) { return 'scroll'; }
            if (!features.spread || window.innerWidth < SPREAD_MIN_WIDTH) { return 'single'; }
            return viewPref === 'single' ? 'single' : 'spread';
        }

        // Record pairing (default): (1,2),(3,4)…; a last odd page sits on the
        // left with the right half held empty. Book pairing (opt in with
        // data-features "spread-pairing=book") matches archive.org BookReader /
        // pdf.js SpreadMode.EVEN: page 1 alone on the right, then (2,3),(4,5)…
        // Returns the page number(s) to show, aligned to the slot order.
        function spreadPagesFor(n) {
            if (effectiveMode() !== 'spread') { return [n]; }
            var total = pdfDoc ? pdfDoc.numPages : 0;
            if (!features.bookPairing) {
                var first = 2 * Math.floor((n - 1) / 2) + 1;
                return [first, (first + 1 <= total) ? first + 1 : null];
            }
            if (n <= 1) { return [null, 1]; }
            var k = Math.floor(n / 2);
            var left = 2 * k;
            var right = 2 * k + 1;
            return [left, (pdfDoc && right <= pdfDoc.numPages) ? right : null];
        }

        // Quarter turns the visitor gave a page, by page number, until they leave.
        // Added to the turn the file itself asks for.
        var turned = {};
        function viewportOf(page, scale) {
            return page.getViewport({ scale: scale, rotation: (page.rotate + (turned[page.pageNumber] || 0)) % 360 });
        }
        function turnText() {
            var d = turned[shownPages[0] || pageNum];
            return d ? ', turned ' + d + ' degrees' : '';
        }
        function rotatePage() {
            if (!pdfDoc) { return; }
            var pages = flow || !shownPages.length ? [pageNum] : shownPages;
            // Both pages of a spread end up turned the same way.
            var d = ((turned[pages[0]] || 0) + 90) % 360;
            pages.forEach(function (n) { if (d) { turned[n] = d; } else { delete turned[n]; } });
            if (flow && flow.scale) { layoutFlow(true); } else { renderView(); }
        }

        function makeSlot(edge) {
            var pageBox = el('div', 'rr-reader__pagebox' + (edge ? ' rr-reader__pagebox--' + edge : ''));
            var canvas = el('canvas', 'rr-reader__canvas');
            var textLayer = el('div', 'rr-reader__textlayer');
            pageBox.appendChild(canvas); pageBox.appendChild(textLayer);
            bindSelection(textLayer);
            return { pageBox: pageBox, canvas: canvas, textLayer: textLayer, textTask: null };
        }

        // Selecting text (0.12.0). The spans sit apart on an absolute layer, so a
        // drag that starts or passes between words lands on the bare layer and
        // the browser selects nothing, or jumps to the end of the page. pdf.js's
        // own viewer fixes this with an "end of content" block behind the spans
        // that, while the button is down, stretches from the press point to the
        // bottom; this is that fix (pdf.js 3.x TextLayerBuilder). A press that
        // starts in a margin or between lines anchors at the nearest word.
        var stalled = null;
        function bindSelection(layer) {
            var dragging = false;
            // A press on a word leaves the drag to the browser. Chromium 156
            // stopped extending a selection while the pointer is over the
            // unselectable block, so there the drag is driven here too
            // (0.12.2). Older browsers still extend it themselves and lose the
            // selection if a script moves it mid-drag, so the first such move
            // settles which kind this browser is (stalled: null until known).
            var pressedOnText = false;
            function extendTo(x, y) {
                var at = caretNear(x, y);
                var sel = window.getSelection();
                if (at && sel && sel.rangeCount) {
                    try { sel.extend(at.node, at.offset); } catch (err) { /* node gone mid-drag */ }
                }
            }
            function overBlock(ev) {
                if (stalled === false) { return; }
                var x = ev.clientX, y = ev.clientY;
                if (stalled) { extendTo(x, y); return; }
                var sel = window.getSelection();
                if (!sel || !sel.rangeCount) { return; }
                var node = sel.focusNode, offset = sel.focusOffset;
                setTimeout(function () {
                    if (stalled !== null) { return; }
                    var now = window.getSelection();
                    if (!now || !now.rangeCount) { return; }
                    stalled = layer.contains(now.focusNode) && now.focusNode === node && now.focusOffset === offset;
                    if (stalled && pressedOnText) { extendTo(x, y); }
                }, 0);
            }
            function end() { return layer.querySelector('.rr-reader__textlayer-end'); }
            function release() {
                dragging = false;
                pressedOnText = false;
                var e = end();
                if (e) { e.style.top = ''; e.classList.remove('is-active'); }
                layer.classList.remove('is-selecting');
            }
            // The text position nearest a point: the caret there when the point is
            // on a word, else the near edge of the closest span.
            function caretNear(x, y) {
                var hit = null;
                if (document.caretPositionFromPoint) {
                    var cp = document.caretPositionFromPoint(x, y);
                    if (cp) { hit = { node: cp.offsetNode, offset: cp.offset }; }
                } else if (document.caretRangeFromPoint) {
                    var cr = document.caretRangeFromPoint(x, y);
                    if (cr) { hit = { node: cr.startContainer, offset: cr.startOffset }; }
                }
                if (hit && hit.node && hit.node.nodeType === 3 && layer.contains(hit.node)) { return hit; }
                var spans = layer.querySelectorAll('span');
                var best = null, bestD = Infinity;
                for (var i = 0; i < spans.length; i++) {
                    var t = spans[i].firstChild;
                    if (!t || t.nodeType !== 3 || !t.length) { continue; }
                    var b = spans[i].getBoundingClientRect();
                    var dy = y < b.top ? b.top - y : (y > b.bottom ? y - b.bottom : 0);
                    var dx = x < b.left ? b.left - x : (x > b.right ? x - b.right : 0);
                    var d = dy * 4 + dx;  // the nearest line first, then along it
                    if (d < bestD) { bestD = d; best = { node: t, offset: x > b.right ? t.length : 0 }; }
                }
                return best;
            }
            layer.addEventListener('mousedown', function (ev) {
                var e = end();
                if (!e || ev.button !== 0) { return; }
                if (ev.target === layer || ev.target === e) {
                    // Pressed between words or in a margin: the browser would anchor
                    // nowhere, so anchor at the nearest text and drive the drag.
                    var at = caretNear(ev.clientX, ev.clientY);
                    var sel = window.getSelection && window.getSelection();
                    if (at && sel && sel.collapse && sel.extend) {
                        ev.preventDefault();
                        sel.collapse(at.node, at.offset);
                        dragging = true;
                    }
                } else {
                    var box = layer.getBoundingClientRect();
                    var r = box.height ? Math.max(0, (ev.clientY - box.top) / box.height) : 0;
                    e.style.top = (r * 100).toFixed(2) + '%';
                    pressedOnText = true;
                }
                e.classList.add('is-active');
                layer.classList.add('is-selecting');
            });
            document.addEventListener('mousemove', function (ev) {
                if (dragging) { extendTo(ev.clientX, ev.clientY); return; }
                if (pressedOnText && ev.target === end()) { overBlock(ev); }
            });
            layer.addEventListener('mouseup', release);
            document.addEventListener('mouseup', release);
        }

        function addEndOfContent(layer) {
            if (layer.querySelector('.rr-reader__textlayer-end')) { return; }
            var e = el('div', 'rr-reader__textlayer-end');
            e.setAttribute('aria-hidden', 'true');
            layer.appendChild(e);
        }

        function cancelSlotText(slot) {
            slot.gen = (slot.gen || 0) + 1;  // a text layer still on its way is for the old page
            if (slot.textTask && typeof slot.textTask.cancel === 'function') {
                try { slot.textTask.cancel(); } catch (e) {}
            }
            slot.textTask = null;
        }

        function buildStage(mode) {
            slots.forEach(cancelSlotText);
            // Hand the drawn pages' memory back now.
            if (flow) { dropFlow(); window.clearTimeout(sayTimer); sayTimer = null; }
            while (stage.firstChild) { stage.removeChild(stage.firstChild); }
            if (poster) { stage.appendChild(poster); }
            slots = [];
            flow = null;
            stage.classList.toggle('is-scroll', mode === 'scroll');
            if (mode === 'scroll') {
                stage.classList.remove('is-spread');
                buildFlow();
            } else if (mode === 'spread') {
                var book = el('div', 'rr-reader__book');
                var left = makeSlot('left');
                var right = makeSlot('right');
                book.appendChild(left.pageBox); book.appendChild(right.pageBox);
                stage.appendChild(book);
                slots = [left, right];
                stage.classList.add('is-spread');
            } else {
                var s = makeSlot();
                stage.appendChild(s.pageBox);
                slots = [s];
                stage.classList.remove('is-spread');
            }
            builtMode = mode;
        }

        function ensureStage() {
            var mode = effectiveMode();
            if (builtMode !== mode) { buildStage(mode); }
        }

        function highlightSlot(slot) {
            if (!activeTerms.length) { return; }
            var spans = slot.textLayer.querySelectorAll('span');
            for (var i = 0; i < spans.length; i++) {
                var low = (spans[i].textContent || '').toLowerCase();
                for (var j = 0; j < activeTerms.length; j++) {
                    if (low.indexOf(activeTerms[j]) !== -1) { spans[i].classList.add('rr-tl-hit'); break; }
                }
            }
            showHit(slot);
        }
        // A search result can sit below the frame's edge: bring its first hit in.
        function showHit(slot) {
            if (!hitWanted || flow || slots[spreadPagesFor(pageNum).indexOf(pageNum)] !== slot) { return; }
            var hit = slot.textLayer.querySelector('.rr-tl-hit');
            if (!hit) { return; }
            hitWanted = false;
            var h = hit.getBoundingClientRect(), f = stage.getBoundingClientRect();
            if (h.top < f.top || h.bottom > f.bottom) { stage.scrollTop += h.top - f.top - stage.clientHeight / 3; }
        }

        function renderTextLayerInto(slot, page, viewport) {
            cancelSlotText(slot);
            while (slot.textLayer.firstChild) { slot.textLayer.removeChild(slot.textLayer.firstChild); }
            slot.textLayer.style.width = Math.floor(viewport.width) + 'px';
            slot.textLayer.style.height = Math.floor(viewport.height) + 'px';
            slot.textLayer.style.setProperty('--total-scale-factor', viewport.scale);
            slot.textLayer.style.setProperty('--scale-factor', viewport.scale);   // the 3.x fallback's name for it
            // The text layer uses the TextLayer class (pdf.js 4 and later), or
            // renderTextLayer in the 3.x fallback. Under a pdf.js with neither, flag the container rather than silently drop
            // selection and highlighting, so the gap is visible to tests and audits.
            var lib = window.pdfjsLib;
            if (!lib || typeof (lib.TextLayer || lib.renderTextLayer) !== 'function') {
                container.setAttribute('data-text-layer', 'unavailable');
                return;
            }
            var gen = slot.gen;
            page.getTextContent().then(function (tc) {
                if (gen !== slot.gen) { return; }
                var given = { textContentSource: tc, container: slot.textLayer, viewport: viewport, textDivs: [] };
                var task = lib.TextLayer ? new lib.TextLayer(given) : lib.renderTextLayer(given);
                // Its own width and height use CSS round(), which older browsers lack.
                // The size is the unturned page's; data-main-rotation turns it.
                slot.textLayer.style.width = Math.floor(viewport.rawDims.pageWidth * viewport.scale) + 'px';
                slot.textLayer.style.height = Math.floor(viewport.rawDims.pageHeight * viewport.scale) + 'px';
                slot.textTask = task;
                (lib.TextLayer ? task.render() : task.promise).then(function () { addEndOfContent(slot.textLayer); highlightSlot(slot); }).catch(function () {});
            }).catch(function () {});
        }

        function paintSlot(slot, page, scale) {
            var viewport = viewportOf(page, scale);
            var ratio = window.devicePixelRatio || 1;
            var cxt = slot.canvas.getContext('2d');
            slot.canvas.width = Math.floor(viewport.width * ratio);
            slot.canvas.height = Math.floor(viewport.height * ratio);
            slot.canvas.style.width = Math.floor(viewport.width) + 'px';
            slot.canvas.style.height = Math.floor(viewport.height) + 'px';
            slot.pageBox.style.width = Math.floor(viewport.width) + 'px';
            slot.pageBox.style.height = Math.floor(viewport.height) + 'px';
            slot.pageBox.style.display = '';
            cxt.setTransform(ratio, 0, 0, ratio, 0, 0);
            slot.drawing = page.render({ canvasContext: cxt, viewport: viewport });
            return slot.drawing.promise.then(function () {
                slot.drawing = null;
                renderTextLayerInto(slot, page, viewport);
            });
        }

        function blankSlot(slot) {
            cancelSlotText(slot);
            while (slot.textLayer.firstChild) { slot.textLayer.removeChild(slot.textLayer.firstChild); }
            slot.pageBox.style.display = 'none';
            slot.pageBox.style.visibility = '';
        }

        // The empty half of a spread (beside the cover, or after a last
        // left-hand page) keeps its place, as in BookReader, so the cover sits
        // on the right and every spread is drawn at one size. Takes the shown
        // page's size; holds nothing.
        function holdSlot(slot, viewport) {
            blankSlot(slot);
            slot.pageBox.style.width = Math.floor(viewport.width) + 'px';
            slot.pageBox.style.height = Math.floor(viewport.height) + 'px';
            slot.pageBox.style.display = '';
            slot.pageBox.style.visibility = 'hidden';
        }

        // A one-page document has no spread to keep: its page is centered.
        function holdsEmptyHalf() {
            return effectiveMode() === 'spread' && !!pdfDoc && pdfDoc.numPages > 1;
        }

        function isEnlarged() {
            return container.classList.contains('rr-reader--lightbox')
                || !!(document.fullscreenElement || document.webkitFullscreenElement);
        }

        function fitScale(bases) {
            var sStyle = window.getComputedStyle(stage);
            var padX = (parseFloat(sStyle.paddingLeft) || 0) + (parseFloat(sStyle.paddingRight) || 0);
            var padY = (parseFloat(sStyle.paddingTop) || 0) + (parseFloat(sStyle.paddingBottom) || 0);
            var present = bases.filter(function (b) { return b; });
            // A held empty half takes the shown page's width.
            if (present.length === 1 && bases.length === 2 && holdsEmptyHalf()) { present = [present[0], present[0]]; }
            var gutter = present.length > 1 ? 4 : 0; // spine margin between leaves
            var avail = (stage.clientWidth ? stage.clientWidth - padX : container.clientWidth) - gutter - 2;
            // Under 760px the stage has no height of its own (only a max-height), so
            // its height is whatever the last render left and must not drive the fit
            // (a small first render would pin every page at the floor). It does
            // have one at 760px and up and in the lightbox / fullscreen.
            var narrow = !!(window.matchMedia && window.matchMedia('(max-width:759px)').matches)
                && !container.classList.contains('rr-reader--lightbox')
                && !(document.fullscreenElement || document.webkitFullscreenElement);
            var maxH = (!narrow && stage.clientHeight) ? stage.clientHeight - padY - 2 : 0;
            var sumW = 0, maxBaseH = 0;
            present.forEach(function (b) { sumW += b.width; if (b.height > maxBaseH) { maxBaseH = b.height; } });
            var scaleW = (avail > 0 && sumW > 0) ? avail / sumW : 1;
            var scaleH = (maxH > 0 && maxBaseH > 0) ? maxH / maxBaseH : Infinity;
            // Upright pages fill the width and the frame scrolls down them (0.14.1):
            // fitted to the height too, a letter page on a laptop was 480px wide,
            // too small to read, beside empty space. A page wider than it is tall
            // (slides, plans) still shows whole. Enlarged may draw larger.
            var upright = present.length > 0 && present.every(function (b) { return b.height > b.width; });
            var fit = upright ? scaleW : Math.min(scaleW, scaleH);
            var most = isEnlarged() ? (present.length > 1 ? 2.2 : 1.8) : (upright && present.length === 1 ? 1.4 : 1.6);
            // Floor 0.3, not 0.5: a 612pt Letter page at 0.5 is 306px, wider than the
            // ~280px stage a phone leaves, so the page spilled out of its frame.
            fit = Math.min(most, Math.max(0.3, fit));
            // The floor never makes a page wider than its frame (0.12.1): a scan
            // 840pt wide at 0.3 is 252px, 11px over a 320px phone's 241px stage.
            if (avail > 0 && sumW > 0) { fit = Math.min(fit, scaleW); }
            return fit * Math.pow(1.15, zoomStep);
        }

        // ---- scroll view ----
        // Every page has a sized, empty leaf; only those on screen and one either
        // side hold a drawn page. A few slots are passed from leaf to leaf, so
        // memory stays flat however long the record is.
        var flow = null;            // { leaves, sizes, tops, scale, pool, on, job }
        var FLOW_GAP = 12;
        function buildFlow() {
            flow = { leaves: [], sizes: [], tops: [], scale: 0, pool: [], on: {}, job: null };
            var frag = document.createDocumentFragment();
            for (var i = 0; i < pdfDoc.numPages; i++) {
                var leaf = el('div', 'rr-reader__leaf');
                flow.leaves.push(leaf); frag.appendChild(leaf);
            }
            stage.appendChild(frag);
        }
        // A page turned on its side is drawn no wider than the frame.
        function leafScale(i, b) {
            return turned[i + 1] ? Math.min(flow.scale, flow.avail / b.width * Math.pow(1.15, zoomStep)) : flow.scale;
        }
        function flowTops(resizeAll) {
            var y = stage.clientTop + (parseFloat(window.getComputedStyle(stage).paddingTop) || 0);
            var base = flow.base;
            for (var i = 0; i < flow.leaves.length; i++) {
                var b = flow.sizes[i] || base;
                var s = leafScale(i, b), h = Math.floor(b.height * s);
                if (resizeAll) {
                    flow.leaves[i].style.width = Math.floor(b.width * s) + 'px';
                    flow.leaves[i].style.height = h + 'px';
                }
                flow.tops[i] = y; y += h + FLOW_GAP;
            }
        }
        // The last leaf that starts at or above y.
        function flowIndexAt(y) {
            var lo = 0, hi = flow.tops.length - 1;
            while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (flow.tops[mid] <= y) { lo = mid; } else { hi = mid - 1; } }
            return lo;
        }
        function flowAvail() {
            var pad = window.getComputedStyle(stage);
            return Math.max(40, stage.clientWidth - (parseFloat(pad.paddingLeft) || 0) - (parseFloat(pad.paddingRight) || 0) - 2);
        }
        // Put the frame somewhere on purpose. The scroll event that follows must not
        // re-read the page from the position: near the end, or zoomed far out, the
        // page asked for is not the one a third of the way down.
        function flowTo(y) { stage.scrollTop = y; flow.held = stage.scrollTop; }
        function layoutFlow(keepPlace) {
            var f = flow;
            pdfDoc.getPage(pageNum).then(function (page) {
                if (f !== flow) { return; }
                // Zoom and resize keep the reader's place inside the page.
                var i = pageNum - 1, part = 0;
                if (keepPlace && f.scale) { part = (stage.scrollTop - f.tops[i]) / Math.max(1, f.leaves[i].offsetHeight); }
                f.sizes[i] = viewportOf(page, 1);
                if (!f.base) { f.base = page.getViewport({ scale: 1 }); }
                f.avail = flowAvail(); f.zoom = zoomStep;
                f.scale = Math.min(isEnlarged() ? 1.8 : 1.4, f.avail / f.base.width) * Math.pow(1.15, zoomStep);
                dropFlow();
                flowTops(true);
                flowTo(f.tops[i] + part * f.leaves[i].offsetHeight - (part ? 0 : 4));
                pageTotal.textContent = '/ ' + pdfDoc.numPages;
                dropPoster();
                flowSeen(true);
                paintFlow();
            }).catch(function () {
                R.fail(container, R.msg('loadFailed', 'The reader could not render this PDF. Use the open or download buttons.'));
            });
        }
        // Drawn pages are named for screen readers; the empty places are not, so there
        // are never hundreds of empty groups to step through.
        function nameLeaf(i, on) {
            if (on) { flow.leaves[i].setAttribute('role', 'group'); flow.leaves[i].setAttribute('aria-label', 'Page ' + (i + 1)); }
            else { flow.leaves[i].removeAttribute('role'); flow.leaves[i].removeAttribute('aria-label'); }
        }
        function releaseLeaf(i) {
            var slot = flow.on[i];
            if (flow.job && flow.job.slot === slot) { flow.job = null; }
            // A page still being drawn is stopped, so its canvas can be used again.
            if (slot.drawing) { try { slot.drawing.cancel(); } catch (e) {} slot.drawing = null; }
            cancelSlotText(slot);
            while (slot.textLayer.firstChild) { slot.textLayer.removeChild(slot.textLayer.firstChild); }
            slot.canvas.width = 0; slot.canvas.height = 0;
            if (slot.pageBox.parentNode) { slot.pageBox.parentNode.removeChild(slot.pageBox); }
            nameLeaf(+i, false); flow.leaves[i].removeAttribute('data-wait');
            delete flow.on[i]; flow.pool.push(slot);
        }
        function dropFlow() { Object.keys(flow.on).forEach(releaseLeaf); }
        // Drawn: what is on screen, one page behind it and three ahead (one ahead when
        // zoomed in, where each page costs far more memory).
        function flowRange() {
            var ahead = zoomStep > 0 ? 1 : 3;
            return [Math.max(0, flowIndexAt(stage.scrollTop) - 1),
                Math.min(flow.leaves.length - 1, flowIndexAt(stage.scrollTop + stage.clientHeight) + ahead)];
        }
        function paintFlow() {
            var f = flow;
            if (!f) { return; }
            var range = flowRange(), here = pageNum - 1;
            Object.keys(f.on).forEach(function (i) { if (+i < range[0] || +i > range[1]) { releaseLeaf(i); } });
            // One page is drawn at a time. The page being read does not wait behind
            // another that is slow to arrive.
            if (f.job && !f.on[here] && here >= range[0] && here <= range[1]) { releaseLeaf(f.job.n); }
            if (f.job) { return; }
            var todo = [];
            for (var i = range[0]; i <= range[1]; i++) { if (!f.on[i]) { todo.push(i); } }
            slots = Object.keys(f.on).map(function (k) { return f.on[k]; });
            if (!todo.length) { return; }
            todo.sort(function (a, b) { return Math.abs(a - here) - Math.abs(b - here); });
            var n = todo[0], slot = f.pool.pop() || makeSlot(), scale = f.scale;
            var job = f.job = { n: n, slot: slot };
            f.on[n] = slot; nameLeaf(n, true);
            f.leaves[n].setAttribute('data-wait', 'Page ' + (n + 1) + ', loading');
            f.leaves[n].appendChild(slot.pageBox);
            pdfDoc.getPage(n + 1).then(function (page) {
                if (f.job !== job) { return; }
                var b = viewportOf(page, 1), was = f.leaves[n].offsetHeight;
                scale = leafScale(n, b);
                f.sizes[n] = b;
                flowTops(false);
                f.leaves[n].style.width = Math.floor(b.width * scale) + 'px';
                f.leaves[n].style.height = Math.floor(b.height * scale) + 'px';
                // A leaf above the reader that turns out taller or shorter must not move the page being read.
                if (n < pageNum - 1) {
                    var wasHeld = f.held === stage.scrollTop, y = stage.scrollTop + f.leaves[n].offsetHeight - was;
                    if (wasHeld) { flowTo(y); } else { stage.scrollTop = y; }
                }
                return paintSlot(slot, page, scale);
            }).then(function () {
                if (f.job === job) { f.leaves[n].removeAttribute('data-wait'); }
            }, function () {
                // One bad page says so; the rest go on.
                if (f.job === job) { slot.drawing = null; f.leaves[n].setAttribute('data-wait', 'Page ' + (n + 1) + ' could not be shown.'); }
            }).then(function () {
                if (f.job !== job) { return; }   // let go: another page took its turn
                f.job = null;
                paintFlow();
            });
        }
        // The page being read: the one a third of the way down the frame.
        function flowSeen(force) {
            var n = flowIndexAt(stage.scrollTop + stage.clientHeight / 3) + 1;
            if (stage.scrollTop + stage.clientHeight >= stage.scrollHeight - 2) { n = flow.leaves.length; }
            if (force) { n = pageNum; }
            if (n === pageNum && !force) { return; }
            pageNum = n; shownPages = [n];
            if (force) { setStatus('Page ' + n + ' of ' + pdfDoc.numPages + turnText() + '.'); } else { sayPageSoon(); }
            updateControls(n);
            R.emit(container, 'pagechange', { pages: [n], total: pdfDoc.numPages, slug: slug });
        }
        var flowTick = false;
        stage.addEventListener('scroll', function () {
            if (!flow || flowTick || !flow.scale) { return; }
            flowTick = true;
            window.requestAnimationFrame(function () {
                flowTick = false;
                if (!flow || !flow.scale) { return; }
                if (flow.held !== stage.scrollTop) { flow.held = -1; flowSeen(false); if (sayTimer) { sayPageSoon(); } }
                paintFlow();
            });
        }, { passive: true });
        function flowGo() {
            if (!flow || !flow.scale) { layoutFlow(false); return; }
            flowTo(flow.tops[pageNum - 1] - 4);
            flowSeen(true);
            clearAllHighlights();
            slots.forEach(highlightSlot);
            paintFlow();
        }

        function renderView() {
            if (!pdfDoc) { return; }
            if (rendering) { queued = true; return; }
            ensureStage();
            if (flow) {
                // A phone's address bar sliding away is a resize that changes nothing here.
                if (flow.scale && flow.zoom === zoomStep && flow.avail === flowAvail()) { paintFlow(); } else { layoutFlow(true); }
                return;
            }
            rendering = true;
            var targets = spreadPagesFor(pageNum);
            shownPages = targets.filter(function (n) { return n; });
            setStatus((R.msg('rendering', 'Rendering page')) + ' ' + (shownPages.join('–') || pageNum) + '…');
            var jobs = targets.map(function (n) {
                return n ? pdfDoc.getPage(n) : Promise.resolve(null);
            });
            Promise.all(jobs).then(function (pages) {
                // Shared scale across both leaves so heights match and the pair fits.
                var bases = pages.map(function (p) { return p ? viewportOf(p, 1) : null; });
                var scale = fitScale(bases);
                var paints = [];
                // Another page starts at its top, or at the passage searched for; a
                // zoom or a resize keeps the place.
                if (shownPages.join() !== paintedPages) { paintedPages = shownPages.join(); stage.scrollTop = 0; stage.scrollLeft = 0; }
                var shownBase = null;
                for (var j = 0; j < bases.length; j++) { if (bases[j]) { shownBase = viewportOf(pages[j], scale); break; } }
                for (var i = 0; i < slots.length; i++) {
                    if (pages[i]) { slots[i].pageBox.style.visibility = ''; paints.push(paintSlot(slots[i], pages[i], scale)); }
                    else if (shownBase && holdsEmptyHalf()) { holdSlot(slots[i], shownBase); }
                    else { blankSlot(slots[i]); }
                }
                return Promise.all(paints);
            }).then(function () {
                pageTotal.textContent = '/ ' + pdfDoc.numPages;
                var shownMax = shownPages.length ? Math.max.apply(null, shownPages) : pageNum;
                dropPoster();
                setStatus((shownPages.length > 1 ? 'Pages ' : 'Page ') + (shownPages.join(' and ') || pageNum) + ' of ' + pdfDoc.numPages + turnText() + '.');
                updateControls(shownMax);
                R.emit(container, 'pagechange', { pages: shownPages.slice(), total: pdfDoc.numPages, slug: slug });
            }).catch(function () {
                R.fail(container, R.msg('loadFailed', 'The reader could not render this PDF. Use the open or download buttons.'));
            }).then(function () {
                rendering = false;
                if (queued) { queued = false; renderView(); }
            });
        }

        // Where the chapters begin, marked under the slider. A range thumb's center
        // travels from half a thumb in to half a thumb short of the end.
        var THUMB = 16, ticked = false;
        function thumbAt(n) {
            var part = (n - 1) / Math.max(1, pdfDoc.numPages - 1);
            return { part: part, inset: THUMB / 2 - part * THUMB };
        }
        function drawTicks() {
            if (ticked) { return; }
            ticked = true;
            chapters.forEach(function (c) {
                if (c.page > pdfDoc.numPages) { return; }
                var at = thumbAt(c.page), tick = el('span', 'rr-reader__tick', { 'aria-hidden': 'true' });
                tick.style.left = 'calc(' + (at.part * 100).toFixed(3) + '% + ' + at.inset.toFixed(1) + 'px)';
                track.appendChild(tick);
            });
        }

        // ---- the page's text beside it ----
        function textOpen() { return !!textPane && !textPane.hidden; }
        function setText(open) {
            textPane.hidden = !open;
            container.classList.toggle('rr-reader--text-open', open);
            textBtn.setAttribute('aria-pressed', open ? 'true' : 'false');
            drawText();
            renderView();
        }
        function drawText() {
            if (!textOpen()) { return; }
            var n = pageNum, seq = ++textSeq;
            localPages().then(function (pages) {
                if (seq !== textSeq) { return; }
                var page = null;
                (pages || []).forEach(function (p) { if (p.n === n) { page = p; } });
                var text = page ? String(page.text || '').replace(/\f/g, '').replace(/^\s*\n|\s+$/g, '') : '';
                textHead.textContent = 'Text of page ' + n;
                textFrom.textContent = !pages ? '' : !text ? 'The document is the record.'
                    : 'Source: ' + (Object.prototype.hasOwnProperty.call(TEXT_SOURCES, page.source) ? TEXT_SOURCES[page.source] : 'not recorded')
                        + '. It can contain errors. The document is the record.';
                while (textBody.firstChild) { textBody.removeChild(textBody.firstChild); }
                appendHighlighted(textBody, !pages ? 'The text could not be loaded.' : text || 'No text was found on this page.', text ? activeTerms : []);
                textPane.scrollTop = 0;
                var hit = textBody.querySelector('mark');
                if (hit) { textPane.scrollTop = Math.max(0, hit.getBoundingClientRect().top - textPane.getBoundingClientRect().top - textPane.clientHeight / 3); }
            });
        }

        function updateControls(shownMax) {
            var has = !!pdfDoc;
            if (textOpen() && textPane.getAttribute('data-page') !== String(pageNum)) { drawText(); }
            if (textPane) { textPane.setAttribute('data-page', String(pageNum)); }
            prev.disabled = !has || pageNum <= 1;
            next.disabled = !has || (shownMax || pageNum) >= pdfDoc.numPages;
            pageInput.value = String(pageNum);
            if (features.scrubber && has) {
                scrub.hidden = pdfDoc.numPages < 3;
                scrubRange.max = String(pdfDoc.numPages);
                drawTicks();
                scrubRange.value = String(pageNum);
                scrubRange.setAttribute('aria-valuetext', scrubText(pageNum));
                scrubOut.textContent = scrubText(pageNum);
            }
            if (chapterBtns.length && has) {
                // The last chapter that has begun on what is shown, so a chapter
                // opening on the right-hand page of a spread counts.
                var at = 0;
                chapters.forEach(function (c, i) { if (c.page <= (shownMax || pageNum)) { at = i; } });
                chapterBtns.forEach(function (b, i) { if (i === at) { b.setAttribute('aria-current', 'true'); } else { b.removeAttribute('aria-current'); } });
            }
            if (scrollBtn) { scrollBtn.setAttribute('aria-pressed', effectiveMode() === 'scroll' ? 'true' : 'false'); }
            var spread = effectiveMode() === 'spread';
            if (scrollBtn) { scrollBtn.style.display = (textOpen() && window.innerWidth < SPREAD_MIN_WIDTH) ? 'none' : ''; }
            if (viewBtn) {
                viewBtn.setAttribute('aria-pressed', spread ? 'true' : 'false');
                viewBtn.style.display = (features.spread && !textOpen() && window.innerWidth >= SPREAD_MIN_WIDTH) ? '' : 'none';
            }
        }

        function go(n) {
            if (!pdfDoc) { return; }
            n = Math.max(1, Math.min(pdfDoc.numPages, n | 0));
            pageNum = n;
            if (flow && effectiveMode() === 'scroll' && !rendering) { flowGo(); return; }
            renderView();
        }

        // Step by a whole spread in two-page mode, by one page in single mode.
        function navStep(dir) {
            if (effectiveMode() === 'spread') {
                var pr = spreadPagesFor(pageNum);
                if (dir > 0) { go((pr[1] || pr[0] || pageNum) + 1); }
                else { go((pr[0] || pr[1] || pageNum) - 1); }
            } else {
                go(pageNum + dir);
            }
        }

        // Flips what is shown (the default included) and saves it as a choice.
        function toggleView() {
            viewPref = (effectiveMode() === 'spread') ? 'single' : 'spread';
            writePref(viewPref);
            renderView(); // ensureStage() inside rebuilds DOM for the new mode
        }
        // Into the scroll view, and back to the paged view it was entered from.
        var pagedPref = viewPref === 'single' ? 'single' : 'spread';
        function toggleScroll() {
            if (effectiveMode() === 'scroll') { viewPref = pagedPref; }
            else { pagedPref = viewPref === 'single' ? 'single' : 'spread'; viewPref = 'scroll'; }
            writePref(viewPref);
            renderView();
        }

        // ---- in-document search ----
        function clearAllHighlights() {
            slots.forEach(function (slot) {
                var hit = slot.textLayer.querySelectorAll('.rr-tl-hit');
                for (var i = 0; i < hit.length; i++) { hit[i].classList.remove('rr-tl-hit'); }
            });
        }

        function clearFind() {
            matches = []; matchIdx = -1; activeTerms = []; drawText();
            while (findResults.firstChild) { findResults.removeChild(findResults.firstChild); }
            findCount.textContent = '';
            findPrev.disabled = true; findNext.disabled = true;
        }

        function gotoMatch(i) {
            if (!matches.length) { return; }
            matchIdx = (i + matches.length) % matches.length;
            findCount.textContent = (matchIdx + 1) + ' of ' + matches.length + (matches.length === 1 ? ' page' : ' pages');
            var pn = matches[matchIdx];
            if (pn && pn > 0) { hitWanted = true; go(pn); } // go() opens the spread containing pn
        }

        function renderFindResults(pages) {
            while (findResults.firstChild) { findResults.removeChild(findResults.firstChild); }
            matches = [];
            pages.forEach(function (p) {
                var pn = (typeof p.page_number === 'number') ? p.page_number : null;
                matches.push(pn);
                var li = document.createElement('li');
                var btn = el('button', 'rr-reader__find-hit', { type: 'button' });
                var label = pn ? ('Page ' + pn) : 'Document text';
                var b = document.createElement('b');
                b.textContent = label;
                btn.appendChild(b);
                appendHighlighted(btn, p.snippet || '', activeTerms);
                btn.addEventListener('click', function () {
                    var idx = matches.indexOf(pn);
                    gotoMatch(idx >= 0 ? idx : 0);
                });

                if (!citeOn) {
                    li.appendChild(btn);
                    findResults.appendChild(li);
                    return;
                }

                // The search response carries exact offsets for this hit, which
                // is everything a span citation needs. Hits where the server
                // could not locate a span fall back to citing the page.
                var hasSpan = (typeof p.offset_start === 'number' && typeof p.offset_end === 'number');
                var start = hasSpan ? p.offset_start : null;
                var end = hasSpan ? p.offset_end : null;
                var row = el('div', 'rr-reader__find-row');
                var cite = el('button', 'rr-reader__find-cite', {
                    type: 'button',
                    'aria-label': hasSpan
                        ? ('Cite this passage on ' + (pn ? 'page ' + pn : 'the document text'))
                        : ('Cite ' + (pn ? 'page ' + pn : 'the document text'))
                });
                cite.textContent = 'Cite';
                cite.addEventListener('click', function () { showCite(pn, start, end); });
                row.appendChild(btn);
                row.appendChild(cite);
                li.appendChild(row);
                findResults.appendChild(li);
            });
            findPrev.disabled = matches.length <= 1;
            findNext.disabled = matches.length <= 1;
            findCount.textContent = matches.length
                ? (matches.length + (matches.length === 1 ? ' page' : ' pages'))
                : 'No matches';
        }

        // Fetched once, on the first search, and kept for the page's life.
        var pagesPromise = null;
        function localPages() {
            if (!pagesPromise) {
                pagesPromise = fetch(pagesUrl, { credentials: 'same-origin' })
                    .then(function (r) { return r.ok ? r.json() : null; })
                    .then(function (json) { return (json && Array.isArray(json.pages)) ? json.pages : null; })
                    .catch(function () { return null; })
                    .then(function (pages) { if (!pages) { pagesPromise = null; } return pages; });
            }
            return pagesPromise;
        }

        function findRequest(val) {
            if (pagesUrl) {
                return localPages().then(function (pages) {
                    return pages ? { pages: R.searchPages(pages, val, 50) } : null;
                });
            }
            if (findCtrl) { try { findCtrl.abort(); } catch (e) {} }
            findCtrl = ('AbortController' in window) ? new AbortController() : null;
            var opts = findCtrl ? { signal: findCtrl.signal, credentials: 'same-origin' } : { credentials: 'same-origin' };
            var url = docSearchUrl + '?slug=' + encodeURIComponent(slug) + '&q=' + encodeURIComponent(val);
            return fetch(url, opts).then(function (r) { return r.ok ? r.json() : null; });
        }

        var findSeq = 0;
        function runFind(val) {
            activeTerms = queryTerms(val);
            var seq = ++findSeq;
            findRequest(val)
                .then(function (json) {
                    if (seq !== findSeq) { return; }  // a later query superseded this one
                    findQuery = val;
                    if (!json || !json.pages) { clearFind(); return; }
                    renderFindResults(json.pages);
                    clearAllHighlights();
                    slots.forEach(highlightSlot);
                    drawText();
                })
                .catch(function (err) { if (!err || err.name !== 'AbortError') { clearFind(); } });
        }

        function scheduleFind(raw) {
            if (findTimer) { clearTimeout(findTimer); findTimer = null; }
            var val = (raw || '').trim();
            if (val.toLowerCase() === findQuery.toLowerCase()) { return; }
            if (!queryTerms(val).length) { findQuery = ''; clearFind(); clearAllHighlights(); return; }
            findTimer = setTimeout(function () { runFind(val); }, 250);
        }

        // ---- citations ----
        // Every string shown here comes from the passage route. Built as DOM
        // nodes so no server string is ever parsed as HTML.
        function renderProvenance(target, p) {
            while (target.firstChild) { target.removeChild(target.firstChild); }
            var bits = [];
            bits.push('Provenance: ' + (p.provenance_level || 'unknown'));
            if (typeof p.offset_start === 'number' && typeof p.offset_end === 'number') {
                bits.push('characters ' + p.offset_start + ' to ' + p.offset_end + ' of the page text');
            }
            bits.push(typeof p.ocr_confidence === 'number'
                ? 'OCR confidence ' + p.ocr_confidence.toFixed(3)
                : 'OCR confidence not recorded');
            target.appendChild(document.createTextNode(bits.join(' · ')));
            if (!p.stable_key) { return; }
            target.appendChild(document.createElement('br'));
            target.appendChild(document.createTextNode('Durable key: '));
            var code = document.createElement('code');
            code.textContent = p.stable_key;
            target.appendChild(code);
            target.appendChild(document.createElement('br'));
            target.appendChild(document.createTextNode(p.minted
                ? 'This span is a curated citation in this reading room.'
                : 'Derived from the published text on request. Nothing was recorded.'));
        }

        function copyFrom(btn, text, label) {
            R.copyText(text).then(function (ok) {
                if (ok) {
                    var was = btn.textContent;
                    btn.textContent = 'Copied';
                    citeLive.textContent = label + ' copied to the clipboard';
                    setTimeout(function () { btn.textContent = was; }, 1800);
                } else {
                    citeLive.textContent = 'Copy failed. Select the ' + label.toLowerCase() + ' text and copy it.';
                }
            });
        }

        function citeFailed() {
            citeNote.hidden = true;
            citeRef.textContent = 'This passage could not be resolved, so no citation is offered.';
            citeQuote.hidden = true;
            citeCopy.hidden = true;
            citeCopyQuote.hidden = true;
            citeProv.textContent = '';
            citeLive.textContent = 'Citation unavailable';
        }

        // The page's own citation from pages.json, or null (no pages file, no
        // cite on that page, or the file failed to load).
        function localCite(page) {
            if (!pagesUrl || !page) { return Promise.resolve(null); }
            return localPages().then(function (pages) {
                var hit = (pages || []).filter(function (p) { return p.n === page; })[0];
                var c = hit && hit.cite;
                return (c && typeof c.reference === 'string' && c.reference) ? c : null;
            });
        }

        // Shows a page citation from pages.json: the same strings the passage
        // route answers for that page, so nothing here is composed. `note` says
        // why a passage citation became a page one.
        function showPageCite(page, c, note) {
            citeTitle.textContent = 'Citation for page ' + page;
            citeNote.textContent = note || '';
            citeNote.hidden = !note;
            citeRef.textContent = c.reference;
            citeCopy.setAttribute('data-cite', c.reference);
            citeCopy.hidden = !copyOn;
            citeQuote.hidden = true;
            citeCopyQuote.hidden = true;
            renderProvenance(citeProv, { provenance_level: c.provenance_level, ocr_confidence: c.ocr_confidence,
                                         offset_start: null, offset_end: null, stable_key: null });
            citeLive.textContent = note ? 'Exact passage unavailable; citing page ' + page
                                        : citeTitle.textContent + ' ready';
            citePanel.focus();
        }

        function openPanel() {
            citePanel.hidden = false;
            citeTitle.textContent = 'Citation';
            citeNote.hidden = true;
            citeRef.textContent = 'Resolving…';
            citeQuote.hidden = true;
            citeCopy.hidden = true;
            citeCopyQuote.hidden = true;
            citeProv.textContent = '';
        }

        function showCite(page, start, end) {
            if (!citeOn) { return; }
            if (citeCtrl) { try { citeCtrl.abort(); } catch (e) {} }
            citeCtrl = null;
            var span = (typeof start === 'number' && typeof end === 'number');
            var seq = ++citeSeq;
            openPanel();
            if (!span) {
                localCite(page).then(function (c) {
                    if (seq !== citeSeq) { return; }
                    if (c) { showPageCite(page, c, ''); } else { askRoute(page, null, null, seq); }
                });
                return;
            }
            askRoute(page, start, end, seq);
        }

        function askRoute(page, start, end, seq) {
            var ctrl = ('AbortController' in window) ? new AbortController() : null;
            citeCtrl = ctrl;
            var opts = ctrl ? { signal: ctrl.signal, credentials: 'same-origin' } : { credentials: 'same-origin' };
            var timer = ctrl ? setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, CITE_TIMEOUT_MS) : null;

            var url = passageUrl + (passageUrl.indexOf('?') === -1 ? '?' : '&') + 'slug=' + encodeURIComponent(slug);
            if (page) { url += '&page=' + encodeURIComponent(page); }
            if (typeof start === 'number' && typeof end === 'number') {
                url += '&start=' + encodeURIComponent(start) + '&end=' + encodeURIComponent(end);
            }

            // Any failure (offline, blocked, an error status, found:false, the
            // timeout) offers the page's own citation where pages.json has it.
            function failed() {
                if (seq !== citeSeq) { return; }
                localCite(page).then(function (c) {
                    if (seq !== citeSeq) { return; }
                    if (c) { showPageCite(page, c, 'The exact passage could not be resolved here; this cites the page.'); }
                    else { citeFailed(); }
                });
            }

            fetch(url, opts)
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (json) {
                    if (timer) { clearTimeout(timer); }
                    if (seq !== citeSeq) { return; }
                    if (!json || !json.found || !json.passage) { failed(); return; }
                    var p = json.passage;
                    citeTitle.textContent = (typeof p.page_number === 'number')
                        ? ('Citation for page ' + p.page_number)
                        : 'Citation for this document';
                    citeRef.textContent = json.reference || '';
                    citeCopy.setAttribute('data-cite', json.reference || '');
                    citeCopy.hidden = !copyOn || !json.reference;
                    if (p.text) {
                        citeQuote.textContent = p.text;
                        citeQuote.hidden = false;
                        citeCopyQuote.setAttribute('data-quote', p.text);
                        citeCopyQuote.hidden = !copyOn;
                    }
                    renderProvenance(citeProv, p);
                    citeLive.textContent = citeTitle.textContent + ' ready';
                    citePanel.focus();
                })
                .catch(function () {
                    if (timer) { clearTimeout(timer); }
                    // A newer citation aborted this one: it owns the panel now.
                    if (seq !== citeSeq) { return; }
                    failed();
                });
        }

        citeBtn.addEventListener('click', function () { showCite(shownPages[0] || pageNum, null, null); });
        citeClose.addEventListener('click', function () {
            citePanel.hidden = true;
            citeLive.textContent = '';
            if (citeOn) {
                // On phones Cite page lives in the More list: open it so the
                // focus has somewhere to land.
                if (moreBtn && citeBtn.offsetParent === null) { setMore(true, false); }
                citeBtn.focus();
            }
        });
        citeCopy.addEventListener('click', function () {
            copyFrom(citeCopy, citeCopy.getAttribute('data-cite') || '', 'Citation');
        });
        citeCopyQuote.addEventListener('click', function () {
            copyFrom(citeCopyQuote, citeCopyQuote.getAttribute('data-quote') || '', 'Quote');
        });

        function toggleLightbox() {
            var active = container.classList.toggle('rr-reader--lightbox');
            if (enlargeBtn) {
                face(enlargeBtn, active ? 'close' : 'enlarge', active ? 'Close' : 'Enlarge');
                enlargeBtn.title = active ? 'Close' : 'Enlarge';
                enlargeBtn.setAttribute('aria-label', active ? 'Close enlarged reader' : 'Enlarge reader');
            }
            // Expose the overlay as a modal dialog to assistive tech; move focus in
            // on open and return it to the trigger on close so keyboard users are
            // not stranded. (Esc closes via escHandler.)
            if (active) {
                container.setAttribute('role', 'dialog');
                container.setAttribute('aria-modal', 'true');
                container.setAttribute('aria-label', 'Enlarged document reader');
                stage.focus();
            } else {
                container.removeAttribute('role');
                container.removeAttribute('aria-modal');
                container.removeAttribute('aria-label');
                if (enlargeBtn && typeof enlargeBtn.focus === 'function') { enlargeBtn.focus(); }
            }
            if (!active && document.fullscreenElement) {
                var exit = document.exitFullscreen || document.webkitExitFullscreen || document.mozCancelFullScreen || document.msExitFullscreen;
                if (exit) { exit.call(document).catch(function () {}); }
            }
            renderView();
        }

        function toggleFullscreen() {
            var isFS = !!(document.fullscreenElement || document.webkitFullscreenElement || document.mozFullScreenElement || document.msFullscreenElement);
            if (!isFS) {
                var req = container.requestFullscreen || container.webkitRequestFullscreen || container.mozRequestFullScreen || container.msRequestFullscreen;
                if (req) { req.call(container).catch(function () {}); }
            } else {
                var exit = document.exitFullscreen || document.webkitExitFullscreen || document.mozCancelFullScreen || document.msExitFullscreen;
                if (exit) { exit.call(document).catch(function () {}); }
            }
        }

        prev.addEventListener('click', function () { navStep(-1); });
        next.addEventListener('click', function () { navStep(1); });
        zoomIn.addEventListener('click', function () { zoomStep = clampZoom(zoomStep + 1); renderView(); });
        zoomOut.addEventListener('click', function () { zoomStep = clampZoom(zoomStep - 1); renderView(); });
        if (viewBtn) {
            viewBtn.addEventListener('click', function () { toggleView(); });
        }
        if (scrollBtn) { scrollBtn.addEventListener('click', toggleScroll); }
        pageInput.addEventListener('change', function () { go(parseInt(pageInput.value, 10) || 1); });
        scrubRange.addEventListener('input', function () {
            var n = parseInt(scrubRange.value, 10) || 1;
            scrubOut.textContent = scrubText(n);
            scrubRange.setAttribute('aria-valuetext', scrubText(n));
            showPeek(n);
        });
        scrubRange.addEventListener('change', function () { hidePeek(); go(parseInt(scrubRange.value, 10) || 1); });
        scrubRange.addEventListener('blur', hidePeek);
        ['pointerup', 'pointercancel'].forEach(function (t) { scrubRange.addEventListener(t, hidePeek); });

        // The little page over the slider. Its number and chapter follow the
        // thumb; the picture is drawn once the drag rests, so a fast sweep
        // fetches nothing.
        function hidePeek() {
            peek.hidden = true; peekSeq++;
            window.clearTimeout(peekTimer);
            if (peekTask) { peekTask.cancel(); peekTask = null; }
        }
        function showPeek(n) {
            if (!pdfDoc) { return; }
            hidePeek();
            var seq = peekSeq, name = '';
            chapters.forEach(function (c) { if (c.page <= n) { name = c.title; } });
            peekText.textContent = 'Page ' + n + (name ? ': ' + name : '');
            peekCanvas.width = 1;  // blank until this page is drawn
            peek.hidden = false;
            var at = thumbAt(n);
            peek.style.left = Math.max(0, Math.min(scrub.clientWidth - peek.offsetWidth, track.offsetLeft + at.part * track.offsetWidth + at.inset - peek.offsetWidth / 2)) + 'px';
            peekTimer = window.setTimeout(function () {
                pdfDoc.getPage(n).then(function (page) {
                    if (seq !== peekSeq) { return; }
                    var b = viewportOf(page, 1), ratio = window.devicePixelRatio || 1;
                    var v = viewportOf(page, Math.min(118 / b.width, 153 / b.height) * ratio);
                    peekCanvas.width = Math.floor(v.width); peekCanvas.height = Math.floor(v.height);
                    peekCanvas.style.width = v.width / ratio + 'px'; peekCanvas.style.height = v.height / ratio + 'px';
                    peekTask = page.render({ canvasContext: peekCanvas.getContext('2d'), viewport: v });
                    return peekTask.promise;
                }).catch(function () { /* cancelled, or a page with no picture: the number still shows */ });
            }, 150);
        }

        // Swipe left or right to turn pages (paged views). Left alone when two
        // fingers are down, the page is zoomed or wider than its frame (then a
        // drag moves around it), or the finger went mostly up or down.
        var touch = null;
        stage.addEventListener('touchstart', function (e) {
            touch = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY, t: Date.now() } : null;
        }, { passive: true });
        stage.addEventListener('touchend', function (e) {
            var s0 = touch; touch = null;
            if (!s0 || !pdfDoc || e.touches.length || effectiveMode() === 'scroll') { return; }
            var dx = e.changedTouches[0].clientX - s0.x, dy = e.changedTouches[0].clientY - s0.y;
            var zoomed = window.visualViewport && window.visualViewport.scale > 1.05;
            var sel = window.getSelection && window.getSelection();
            if (zoomed || stage.scrollWidth > stage.clientWidth + 2 || (sel && !sel.isCollapsed)) { return; }
            if (Math.abs(dx) < 50 || Math.abs(dx) < 2 * Math.abs(dy) || Date.now() - s0.t > 800) { return; }
            navStep(dx < 0 ? 1 : -1);
        }, { passive: true });

        if (enlargeBtn) {
            enlargeBtn.addEventListener('click', toggleLightbox);
        }
        if (fullscreenBtn) {
            fullscreenBtn.addEventListener('click', toggleFullscreen);
            var fsChangeHandler = function () {
                var isFS = (document.fullscreenElement === container || document.webkitFullscreenElement === container || document.mozFullScreenElement === container || document.msFullscreenElement === container);
                face(fullscreenBtn, isFS ? 'close' : 'full', isFS ? 'Exit Fullscreen' : 'Fullscreen');
                fullscreenBtn.setAttribute('aria-pressed', isFS ? 'true' : 'false');
            };
            document.addEventListener('fullscreenchange', fsChangeHandler);
            document.addEventListener('webkitfullscreenchange', fsChangeHandler);
            document.addEventListener('mozfullscreenchange', fsChangeHandler);
            document.addEventListener('MSFullscreenChange', fsChangeHandler);
        }

        if (rotateBtn) { rotateBtn.addEventListener('click', rotatePage); }
        if (textBtn) { textBtn.addEventListener('click', function () { setText(textPane.hidden); }); }

        // Phone toolbar: "More" and "Search" are disclosure buttons.
        function setMore(open, refocus) {
            container.classList.toggle('rr-reader--more-open', open);
            moreBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
            if (!open && refocus) { moreBtn.focus(); }
        }
        if (moreBtn) {
            moreBtn.addEventListener('click', function () {
                setMore(!container.classList.contains('rr-reader--more-open'), false);
            });
        }
        // The drawer. Either button opens it at its own control; the button it was
        // opened with, or Escape, closes it. The page is fitted again each time.
        function setPanel(open, field, from) {
            var was = !panel.hidden;
            panel.hidden = !open;
            container.classList.toggle('rr-reader--panel-open', open);
            drawers.forEach(function (d) {
                if (!d[0]) { return; }
                var mine = open && d[0] === from;
                d[0].setAttribute('aria-expanded', mine ? 'true' : 'false');
                d[2].hidden = !mine;
            });
            // The chapter being read is the one to land on.
            if (open && from === chapterBtn) { field = chapterRow.querySelector('[aria-current]') || field; }
            if (open) { panelFrom = from; field.focus(); } else if (panelFrom) { panelFrom.focus(); panelFrom = null; }
            if (open !== was) { renderView(); }
        }
        var panelFrom = null;
        var drawers = [[searchBtn, findInput, findSect], [chapterBtn, chapterBtns[0], chapterSect],
            [adjustBtn, adjustFirst, adjustSect], [downloadBtn, downloadFirst, downloadSect]];
        drawers.forEach(function (pair) {
            if (!pair[0]) { return; }
            pair[0].setAttribute('aria-controls', panel.id);
            pair[0].addEventListener('click', function () {
                setPanel(panel.hidden || panelFrom !== pair[0], pair[1], pair[0]);
            });
        });
        // Share: one button, its options in a small menu above it. The site's own
        // options ([data-rr-share-options]: email, networks, the device's sheet) move
        // in from the page header once the reader is up, so a reader that fails
        // leaves them where they were.
        var sharePage = null;
        function setShare(open) {
            sharePop.hidden = !open;
            shareBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
            if (open) { sharePage.textContent = 'Copy link to page ' + pageNum; sharePage.focus(); }
        }
        function adoptShare() {
            if (!shareBtn || sharePage) { return; }
            var said = el('span', 'rr-reader__share-said', { role: 'status', 'aria-live': 'polite' });
            sharePage = el('button', 'rr-reader__find-cite', { type: 'button' });
            sharePage.addEventListener('click', function () {
                var base = container.getAttribute('data-share-url') || window.location.href.split('#')[0];
                R.copyText(base + '#page-' + pageNum).then(function (ok) {
                    said.textContent = ok ? 'Link to page ' + pageNum + ' copied' : 'Copy failed. The address bar has the link.';
                });
            });
            sharePop.appendChild(sharePage);
            var site = document.querySelector('[data-rr-share-options]');
            if (site) {
                var home = site.parentNode;
                sharePop.appendChild(site);
                if (home && home.hasAttribute('data-rr-share-home')) { home.hidden = true; }
            }
            sharePop.appendChild(said);
            shareBtn.addEventListener('click', function () { setShare(sharePop.hidden); });
            document.addEventListener('click', function (e) {
                if (!sharePop.hidden && !shareBtn.parentNode.contains(e.target)) { setShare(false); }
            });
        }
        var escHandler = function (e) {
            if (e.key !== 'Escape') { return; }
            if (sharePop && !sharePop.hidden) {
                setShare(false); shareBtn.focus();
            } else if (!panel.hidden && panel.contains(document.activeElement)) {
                setPanel(false);
            } else if (container.classList.contains('rr-reader--lightbox')) {
                toggleLightbox();
            } else if (moreBtn && container.classList.contains('rr-reader--more-open') && moreBtn.offsetParent !== null) {
                setMore(false, true);
            }
        };
        window.addEventListener('keydown', escHandler);

        // Focus trap for the lightbox overlay (a CSS modal, not native fullscreen,
        // so the browser does not constrain Tab for us). While open, Tab / Shift+Tab
        // cycle within the reader's own controls instead of escaping to the page
        // behind. Native :fullscreen already confines focus, so we only trap the
        // lightbox class.
        function focusableEls() {
            var sel = 'button:not([disabled]),[href],input:not([disabled]),select:not([disabled]),[tabindex]:not([tabindex="-1"])';
            return Array.prototype.filter.call(container.querySelectorAll(sel), function (node) {
                return node.offsetWidth > 0 || node.offsetHeight > 0 || node === document.activeElement;
            });
        }
        container.addEventListener('keydown', function (e) {
            if (e.key !== 'Tab' || !container.classList.contains('rr-reader--lightbox')) { return; }
            var foc = focusableEls();
            if (!foc.length) { return; }
            var first = foc[0], last = foc[foc.length - 1];
            if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
            else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
            else if (foc.indexOf(document.activeElement) === -1) { e.preventDefault(); first.focus(); }
        });

        findInput.addEventListener('input', function () { scheduleFind(findInput.value); });
        findInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); if (matches.length) { gotoMatch(matchIdx + 1); } else { scheduleFind(findInput.value); } }
        });
        findPrev.addEventListener('click', function () { gotoMatch(matchIdx - 1); });
        findNext.addEventListener('click', function () { gotoMatch(matchIdx + 1); });
        // Keys work from anywhere in the reader except its fields, the drawer and
        // the menus, which need them, and never with Ctrl, Alt or Cmd (browser shortcuts).
        container.addEventListener('keydown', function (e) {
            if (e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey) { return; }
            if (/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName) || !pdfDoc) { return; }
            // The text scrolls with the keys that scroll; the arrows still turn the page.
            if (textPane && textPane.contains(e.target) && /^(PageDown|PageUp|Home|End)$/.test(e.key)) { return; }
            if (panel.contains(e.target) || citePanel.contains(e.target) || (sharePop && sharePop.contains(e.target))) { return; }
            var scrolls = effectiveMode() === 'scroll', k = e.key;
            if (k === 'ArrowRight') { navStep(1); }
            else if (k === 'ArrowLeft') { navStep(-1); }
            else if (k === 'PageDown' || k === 'PageUp') {
                if (scrolls) { stage.scrollTop += (k === 'PageDown' ? 0.9 : -0.9) * stage.clientHeight; }
                else { navStep(k === 'PageDown' ? 1 : -1); }
            }
            else if (k === 'Home') { go(1); }
            else if (k === 'End') { go(pdfDoc.numPages); }
            else if (k === '+' || k === '=') { zoomStep = clampZoom(zoomStep + 1); renderView(); }
            else if (rotateBtn && (k === 'r' || k === 'R')) { rotatePage(); }
            else if (k === '-') { zoomStep = clampZoom(zoomStep - 1); renderView(); }
            else { return; }
            e.preventDefault();
        });
        window.addEventListener('resize', function () {
            if (!pdfDoc) { return; }
            window.clearTimeout(resizeTimer);
            // A resize may cross the spread breakpoint (mode flip) — renderView's
            // ensureStage() rebuilds the DOM when effectiveMode changes.
            resizeTimer = window.setTimeout(function () { renderView(); }, 180);
        });
        window.addEventListener('hashchange', function () {
            var hp = pageFromHash();
            if (hp >= 1) { go(hp); reveal(); }
        });
        // Bring the reader into view when a link elsewhere on the page turned it.
        function reveal() {
            var r = stage.getBoundingClientRect();
            if (r.top < 0 || r.top > window.innerHeight * 0.6) { container.scrollIntoView({ block: 'start' }); }
        }
        // Page links around the reader (attachments, the start line). hashchange alone
        // misses a second click on the same link, whose address is already there.
        document.addEventListener('click', function (e) {
            if (e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || !pdfDoc) { return; }
            var a = e.target.closest ? e.target.closest('a[href*="#page-"]') : null;
            if (!a || a.target === '_blank' || a.href.split('#')[0] !== window.location.href.split('#')[0]) { return; }
            var m = /^#page-(\d+)$/.exec(a.hash);
            if (!m) { return; }
            go(+m[1]); reveal();
            stage.focus({ preventScroll: true });
        });
        // A start link opens the file itself until there is a reader to turn.
        function adoptPageLinks() {
            Array.prototype.forEach.call(document.querySelectorAll('a[data-rr-page]'), function (a) {
                a.setAttribute('href', '#page-' + parseInt(a.getAttribute('data-rr-page'), 10));
            });
        }

        // A folder shipped beside pdf.js, under its own name.
        function besidePdfJs(folder) { return new URL(folder + '/', new URL(config.pdfJsUrl, window.location.href)).href; }
        var oldPdfJs = false;       // the fallback copy is in use

        function addPdfJs(src, module, ok, failed) {
            var s = document.createElement('script'), settled = false;
            function settle(then) {
                if (settled) { return; }
                settled = true; window.removeEventListener('error', onError);
                then();
            }
            // A browser too old to parse pdf.js may fire neither load nor error on the
            // script, only an error on the window that names the file.
            function onError(e) { if (e.filename && e.filename === s.src) { settle(failed); } }
            window.addEventListener('error', onError);
            if (module) { s.type = 'module'; }
            s.src = src; s.async = true;
            s.addEventListener('load', function () { settle(window.pdfjsLib ? ok : failed); });
            s.addEventListener('error', function () { settle(failed); });
            document.head.appendChild(s);
        }

        // pdf.js 6 is an ES module (it still sets window.pdfjsLib) and supports Chrome 125,
        // Safari 18 and Firefox ESR or newer. Older browsers, found by a function that arrived
        // with those, get the last 3.x instead, and so does any browser the new one fails in.
        function withPdfJs(cb) {
            function ready(worker) {
                if (worker) { window.pdfjsLib.GlobalWorkerOptions.workerSrc = worker; }
                cb();
            }
            if (window.pdfjsLib) { oldPdfJs = typeof window.pdfjsLib.TextLayer !== 'function'; return ready(config.pdfWorkerUrl); }
            if (!config.pdfJsUrl) { R.fail(container, R.msg('loadFailed', 'The PDF reader is unavailable. Use the open or download buttons.')); return; }
            function useOld() {
                var dir = besidePdfJs(PDFJS_FALLBACK);
                oldPdfJs = true;
                addPdfJs(dir + 'pdf.min.js', false, function () { ready(dir + 'pdf.worker.min.js'); }, function () {
                    R.fail(container, R.msg('loadFailed', 'The PDF reader could not load. Use the open or download buttons.'));
                });
            }
            if (typeof URL.parse !== 'function') { return useOld(); }
            addPdfJs(config.pdfJsUrl, true, function () { ready(config.pdfWorkerUrl); }, useOld);
        }

        withPdfJs(function () {
            if (!window.pdfjsLib) { R.fail(container, R.msg('loadFailed', 'The PDF reader is unavailable. Use the open or download buttons.')); return; }
            setStatus(R.msg('loading', 'Loading PDF…'));
            // Large scans can take a long time over a slow link. Do not leave the
            // reader staring at "Loading": after a while, offer the file directly
            // while the load continues in the background.
            loadTimer = window.setTimeout(function () {
                if (!pdfDoc) {
                    R.fail(container, R.msg('slowLoad', 'This file is taking a long time to load. You can keep waiting or open it directly.'));
                }
            }, config.slowLoadMs > 0 ? config.slowLoadMs : LOAD_SLOW_MS);
            // wasmUrl: the decoders for JPEG 2000 and JBIG2 scans and for ICC color,
            // in a folder beside pdf.js named for its version. Without it those scans
            // draw blank. They load only when a page needs one.
            // isEvalSupported:false closes CVE-2024-4367 in the 3.x fallback, which has
            // no upstream fix; pdf.js 6 ignores it.
            // disableStream + disableAutoFetch: fetch the byte ranges the shown
            // pages need and stop. Without both, pdf.js goes on to download the
            // whole file behind the reader (R030680, 41 MB: 24 MB eight seconds
            // after page 1, against 2.4 MB with both; measured 2026-12-15).
            window.pdfjsLib.getDocument({ url: ctx.fileUrl, wasmUrl: oldPdfJs ? null : besidePdfJs('wasm-' + window.pdfjsLib.version), isEvalSupported: false, disableStream: true, disableAutoFetch: true }).promise.then(function (pdf) {
                window.clearTimeout(loadTimer);
                // A slow load already put the fallback links back; the reader
                // has the file now, so take the page back from them.
                container.removeAttribute('data-reader-failed');
                var restored = container.querySelector('[data-reader-fallback]');
                if (restored) { restored.parentNode.removeChild(restored); }
                pdfDoc = pdf;
                var hp = pageFromHash();
                pageNum = (hp >= 1) ? Math.min(hp, pdf.numPages) : 1;
                ensureStage();
                renderView();
                adoptShare();
                adoptPageLinks();
                R.emit(container, 'ready', { total: pdf.numPages, slug: slug });
            }).catch(function () {
                window.clearTimeout(loadTimer);
                R.fail(container, R.msg('loadFailed', 'The reader could not open this PDF. Use the open or download buttons.'));
            });
        });
    }

    window.RRReader.register({
        id: 'pdf',
        accepts: function (ext, mime) { return ext === 'pdf' || mime === 'application/pdf'; },
        mount: mount
    });
})();
