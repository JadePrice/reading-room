(function () {
    'use strict';

    // Audio player for mp3/m4a/ogg/opus/wav/flac records. Uses the browser's
    // native <audio controls preload="metadata"> element (zero third-party
    // vendor dependencies), adds accessible skip/speed/#t= citation controls,
    // and optionally loads a timestamped transcript JSON sidecar whose lines
    // seek the player on click and highlight during playback.
    //
    // Security & contract: pure DOM node construction (no innerHTML), same-origin
    // size-capped transcript fetch (2 MB), mandatory machine-transcript notice,
    // and prefers-reduced-motion compliance.

    if (!window.RRReader) {
        return;
    }

    var EXTS = { mp3: 1, m4a: 1, ogg: 1, opus: 1, wav: 1, flac: 1 };
    var MAX_TRANSCRIPT_SIZE = 2 * 1024 * 1024; // 2 MB cap on sidecar JSON
    var SPEEDS = [0.75, 1, 1.25, 1.5, 2];

    function accepts(ext, mime) {
        return !!EXTS[ext] || (!!mime && mime.indexOf('audio/') === 0);
    }

    function formatTime(secs) {
        var s = Math.max(0, Math.floor(Number(secs) || 0));
        var h = Math.floor(s / 3600);
        var m = Math.floor((s % 3600) / 60);
        var r = s % 60;
        var pad = function (n) { return n < 10 ? '0' + n : String(n); };
        return h > 0 ? (h + ':' + pad(m) + ':' + pad(r)) : (pad(m) + ':' + pad(r));
    }

    // Parse #t=95, #t=1m35s, #t=01:35, or #t=1:02:03 into seconds (or null).
    function parseTimeHash(hash) {
        var h = String(hash || '');
        var m = h.match(/(?:^|[#&])t=([0-9hms:.]+)/i);
        if (!m) { return null; }
        var raw = m[1];
        if (/^\d+(?:\.\d+)?$/.test(raw)) {
            return parseFloat(raw);
        }
        var colon = raw.match(/^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$/);
        if (colon) {
            return (parseInt(colon[1] || '0', 10) * 3600)
                + (parseInt(colon[2], 10) * 60)
                + parseFloat(colon[3]);
        }
        var hms = raw.match(/^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?$/i);
        if (hms && (hms[1] || hms[2] || hms[3])) {
            return (parseInt(hms[1] || '0', 10) * 3600)
                + (parseInt(hms[2] || '0', 10) * 60)
                + parseFloat(hms[3] || '0');
        }
        return null;
    }

    function prefersReducedMotion() {
        return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    }

    // Relative luminance (0..1) of the first non-transparent background behind el.
    // Canvas normalises any CSS colour syntax (rgb, oklch, color()) to sRGB bytes.
    function surfaceLuminance(el) {
        var canvas = document.createElement('canvas');
        canvas.width = canvas.height = 1;
        var c2d = canvas.getContext && canvas.getContext('2d');
        if (!c2d) { return null; }
        for (var node = el; node && node.nodeType === 1; node = node.parentElement) {
            var bg = window.getComputedStyle(node).backgroundColor;
            if (!bg || bg === 'transparent' || /rgba\([^)]*,\s*0\)$/.test(bg)) { continue; }
            c2d.clearRect(0, 0, 1, 1);
            c2d.fillStyle = '#fff';
            c2d.fillRect(0, 0, 1, 1);
            c2d.fillStyle = bg;
            c2d.fillRect(0, 0, 1, 1);
            var px = c2d.getImageData(0, 0, 1, 1).data;
            var lin = function (v) { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
            return 0.2126 * lin(px[0]) + 0.7152 * lin(px[1]) + 0.0722 * lin(px[2]);
        }
        return null;
    }

    function injectStylesOnce() {
        if (document.getElementById('rr-reader-audio-css')) { return; }
        var style = document.createElement('style');
        style.id = 'rr-reader-audio-css';
        style.textContent = [
            '.rr-audio{display:flex;flex-direction:column;gap:.75rem;padding:1rem;',
            'background:var(--rr-paper-raised,oklch(99% .004 85));color:var(--rr-ink,oklch(25% .02 60));',
            'border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:3px;}',
            '.rr-audio__player{width:100%;display:block;min-height:44px;}',
            '.rr-audio__bar{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;}',
            '.rr-audio__btn,.rr-audio__rate{min-height:44px;min-width:44px;padding:.45rem .75rem;',
            'font:inherit;font-size:.875rem;line-height:1.2;border-radius:3px;cursor:pointer;',
            'background:var(--rr-paper,oklch(97% .006 85));color:var(--rr-ink,oklch(25% .02 60));',
            'border:1px solid var(--rr-rule,oklch(85% .012 80));}',
            '.rr-audio__btn:focus-visible,.rr-audio__rate:focus-visible,.rr-audio__seg-btn:focus-visible{',
            'outline:2px solid var(--rr-focus,oklch(48% .13 25));outline-offset:2px;}',
            '.rr-audio__rate-label{display:inline-flex;align-items:center;gap:.35rem;font-size:.875rem;}',
            '.rr-audio__notice{margin:0;padding:.5rem .75rem;font-size:.875rem;line-height:1.45;',
            'background:var(--rr-paper,oklch(97% .006 85));border-left:2px solid var(--rr-focus,oklch(48% .13 25));}',
            '.rr-audio__transcript{position:relative;margin:0;padding:0;list-style:none;max-height:60vh;overflow:auto;',
            'border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:3px;}',
            '.rr-audio__seg{display:flex;gap:.75rem;align-items:flex-start;padding:.5rem .75rem;',
            'border-bottom:1px solid var(--rr-rule,oklch(85% .012 80));}',
            '.rr-audio__seg:last-child{border-bottom:0;}',
            // Tint over whatever surface the room uses, so the ink colour keeps its contrast in light and dark themes.
            '.rr-audio__seg[aria-current="true"]{background:rgba(128,128,128,.16);',
            'background:var(--rr-highlight,color-mix(in srgb,var(--rr-focus,#a33a2c) 16%,transparent));',
            'box-shadow:inset 4px 0 0 var(--rr-focus,oklch(48% .13 25));}',
            '.rr-audio__seg-btn{flex:0 0 auto;min-height:44px;min-width:44px;padding:.2rem .45rem;border-radius:3px;cursor:pointer;',
            'font-family:var(--rr-mono,ui-monospace,Menlo,Consolas,monospace);font-size:.8125rem;',
            'background:var(--rr-paper,oklch(97% .006 85));color:var(--rr-ink,oklch(25% .02 60));',
            'border:1px solid var(--rr-rule,oklch(85% .012 80));}',
            '.rr-audio__seg-body{flex:1 1 auto;font-size:.9375rem;line-height:1.5;overflow-wrap:anywhere;}',
            '.rr-audio__speaker{font-weight:600;margin-right:.35rem;}',
            '.rr-audio__wave{position:relative;display:block;width:100%;height:60px;padding:6px 4px;box-sizing:border-box;',
            'background:var(--rr-paper,oklch(97% .006 85));border:1px solid var(--rr-rule,oklch(85% .012 80));border-radius:3px;',
            'cursor:pointer;touch-action:none;user-select:none;-webkit-user-select:none;}',
            '.rr-audio__wave:focus-visible{outline:2px solid var(--rr-focus,oklch(48% .13 25));outline-offset:2px;}',
            '.rr-audio__wave-svg{display:block;width:100%;height:100%;overflow:visible;}',
            '.rr-audio__wave-bg rect{fill:var(--rr-rule,oklch(75% .015 80));}',
            '.rr-audio__wave-fg rect{fill:var(--rr-accent,var(--rr-focus,oklch(48% .13 25)));}',
            '.rr-audio__wave-head{stroke:var(--rr-ink,oklch(25% .02 60));stroke-width:2;}',
            '@media (prefers-reduced-motion:reduce){.rr-audio,.rr-audio *{scroll-behavior:auto !important;transition:none !important;}}'
        ].join('');
        document.head.appendChild(style);
    }

    function readCappedText(response, maxBytes) {
        var cl = response.headers.get('content-length');
        if (cl && parseInt(cl, 10) > maxBytes) {
            return Promise.reject(new Error('too-large'));
        }
        if (!response.body || !response.body.getReader) {
            return response.text().then(function (t) {
                if (t.length > maxBytes) { throw new Error('too-large'); }
                return t;
            });
        }
        var reader = response.body.getReader();
        var decoder = new TextDecoder();
        var text = '';
        var bytesRead = 0;
        function pump() {
            return reader.read().then(function (res) {
                if (res.done) { return text + decoder.decode(); }
                bytesRead += res.value.byteLength;
                if (bytesRead > maxBytes) {
                    reader.cancel();
                    throw new Error('too-large');
                }
                text += decoder.decode(res.value, { stream: true });
                return pump();
            });
        }
        return pump();
    }

    function mount(container, ctx) {
        var R = window.RRReader;
        injectStylesOnce();
        container.classList.add('rr-reader--audio');

        // Hide the server fallback while the audio player mounts; R.fail() restores it on error.
        var fb = container.querySelector('[data-reader-fallback]');
        if (fb) { fb.hidden = true; }

        var wrap = document.createElement('div');
        wrap.className = 'rr-audio';
        wrap.setAttribute('role', 'region');
        wrap.setAttribute('aria-label', R.msg('audioRegion', 'Audio recording player'));

        var audio = document.createElement('audio');
        audio.className = 'rr-audio__player';
        audio.controls = true;
        audio.preload = 'metadata';

        var source = document.createElement('source');
        source.src = ctx.fileUrl;
        var playMime = ctx.viewMime || ctx.mime || '';
        if (playMime) { source.type = playMime; }
        audio.appendChild(source);

        // Deep-link #t= seeking (initial load + hashchange)
        var pendingSeek = parseTimeHash(window.location.hash);
        function applySeek(sec) {
            if (sec === null || !isFinite(sec) || sec < 0) { return; }
            if (audio.readyState >= 1) {
                var dur = isFinite(audio.duration) ? audio.duration : sec;
                audio.currentTime = Math.min(dur, sec);
                pendingSeek = null;
            } else {
                pendingSeek = sec;
            }
        }

        // Precomputed waveform scrubber above <audio> when ctx.peaks is provided
        var syncWave = null;
        if (Array.isArray(ctx.peaks) && ctx.peaks.length > 0 && document.createElementNS) {
            (function () {
                var SVG_NS = 'http://www.w3.org/2000/svg';
                var n = ctx.peaks.length;
                var totalW = n * 4;
                var uid = (container.getAttribute('data-reader-id') || 'w') + '-' + Math.random().toString(36).slice(2, 7);
                var clipId = 'rr-wave-clip-' + uid;

                var wave = document.createElement('div');
                wave.className = 'rr-audio__wave';
                wave.setAttribute('role', 'slider');
                wave.tabIndex = 0;
                wave.setAttribute('aria-label', R.msg('audioTimeline', 'Audio timeline'));
                wave.setAttribute('aria-valuemin', '0');
                wave.setAttribute('aria-valuemax', '0');
                wave.setAttribute('aria-valuenow', '0');
                wave.setAttribute('aria-valuetext', '00:00');

                var svg = document.createElementNS(SVG_NS, 'svg');
                svg.setAttribute('class', 'rr-audio__wave-svg');
                svg.setAttribute('viewBox', '0 0 ' + totalW + ' 48');
                svg.setAttribute('preserveAspectRatio', 'none');
                svg.setAttribute('aria-hidden', 'true');

                var defs = document.createElementNS(SVG_NS, 'defs');
                var clip = document.createElementNS(SVG_NS, 'clipPath');
                clip.setAttribute('id', clipId);
                var clipRect = document.createElementNS(SVG_NS, 'rect');
                clipRect.setAttribute('x', '0');
                clipRect.setAttribute('y', '0');
                clipRect.setAttribute('width', '0');
                clipRect.setAttribute('height', '48');
                clip.appendChild(clipRect);
                defs.appendChild(clip);
                svg.appendChild(defs);

                var bgG = document.createElementNS(SVG_NS, 'g');
                bgG.setAttribute('class', 'rr-audio__wave-bg');
                var fgG = document.createElementNS(SVG_NS, 'g');
                fgG.setAttribute('class', 'rr-audio__wave-fg');
                fgG.setAttribute('clip-path', 'url(#' + clipId + ')');

                for (var pi = 0; pi < n; pi++) {
                    var val = Math.max(0, Math.min(100, Number(ctx.peaks[pi]) || 0));
                    var h = Math.max(3, Math.round((val / 100) * 42));
                    var y = ((48 - h) / 2).toFixed(1);
                    var x = (pi * 4 + 0.5).toFixed(1);
                    var rBg = document.createElementNS(SVG_NS, 'rect');
                    rBg.setAttribute('x', x);
                    rBg.setAttribute('y', y);
                    rBg.setAttribute('width', '2.8');
                    rBg.setAttribute('height', String(h));
                    rBg.setAttribute('rx', '1.4');
                    bgG.appendChild(rBg);

                    var rFg = rBg.cloneNode(false);
                    fgG.appendChild(rFg);
                }

                var head = document.createElementNS(SVG_NS, 'line');
                head.setAttribute('class', 'rr-audio__wave-head');
                head.setAttribute('x1', '0');
                head.setAttribute('y1', '2');
                head.setAttribute('x2', '0');
                head.setAttribute('y2', '46');

                svg.appendChild(bgG);
                svg.appendChild(fgG);
                svg.appendChild(head);
                wave.appendChild(svg);
                wrap.appendChild(wave);

                var rafId = 0;
                syncWave = function () {
                    var dur = (isFinite(audio.duration) && audio.duration > 0) ? audio.duration : 0;
                    var cur = Math.max(0, audio.currentTime || 0);
                    var ratio = dur > 0 ? Math.min(1, cur / dur) : 0;
                    var px = (ratio * totalW).toFixed(2);
                    clipRect.setAttribute('width', px);
                    head.setAttribute('x1', px);
                    head.setAttribute('x2', px);
                    wave.setAttribute('aria-valuemax', String(Math.round(dur)));
                    wave.setAttribute('aria-valuenow', String(Math.round(cur)));
                    wave.setAttribute('aria-valuetext', dur > 0 ? (formatTime(cur) + ' of ' + formatTime(dur)) : formatTime(cur));
                };

                function pumpRaf() {
                    rafId = 0;
                    syncWave();
                    if (!audio.paused && !audio.ended && !prefersReducedMotion() && window.requestAnimationFrame) {
                        rafId = window.requestAnimationFrame(pumpRaf);
                    }
                }
                audio.addEventListener('play', function () {
                    if (!rafId && !prefersReducedMotion() && window.requestAnimationFrame) {
                        rafId = window.requestAnimationFrame(pumpRaf);
                    }
                });
                audio.addEventListener('pause', function () {
                    if (rafId && window.cancelAnimationFrame) { window.cancelAnimationFrame(rafId); rafId = 0; }
                    syncWave();
                });

                function seekClientX(clientX) {
                    var rect = wave.getBoundingClientRect();
                    if (!rect.width) { return; }
                    var ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
                    var dur = isFinite(audio.duration) && audio.duration > 0 ? audio.duration : 0;
                    if (dur > 0) {
                        applySeek(ratio * dur);
                        syncWave();
                    }
                }
                var dragging = false;
                wave.addEventListener('pointerdown', function (e) {
                    if (e.button && e.button !== 0) { return; }
                    dragging = true;
                    if (wave.setPointerCapture) {
                        try { wave.setPointerCapture(e.pointerId); } catch (err) {}
                    }
                    seekClientX(e.clientX);
                });
                wave.addEventListener('pointermove', function (e) {
                    if (!dragging) { return; }
                    seekClientX(e.clientX);
                });
                wave.addEventListener('pointerup', function () { dragging = false; });
                wave.addEventListener('pointercancel', function () { dragging = false; });

                wave.addEventListener('keydown', function (e) {
                    var dur = isFinite(audio.duration) && audio.duration > 0 ? audio.duration : 0;
                    if (!dur) { return; }
                    var cur = audio.currentTime || 0;
                    var target = null;
                    if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') { target = Math.max(0, cur - 5); }
                    else if (e.key === 'ArrowRight' || e.key === 'ArrowUp') { target = Math.min(dur, cur + 5); }
                    else if (e.key === 'PageDown') { target = Math.max(0, cur - 15); }
                    else if (e.key === 'PageUp') { target = Math.min(dur, cur + 15); }
                    else if (e.key === 'Home') { target = 0; }
                    else if (e.key === 'End') { target = dur; }
                    if (target !== null) {
                        e.preventDefault();
                        applySeek(target);
                        syncWave();
                    }
                });
            })();
        }

        wrap.appendChild(audio);

        // Match the native control's light/dark look to the surface it sits on.
        function syncScheme() {
            var lum = surfaceLuminance(container);
            if (lum !== null) { audio.style.colorScheme = lum < 0.2 ? 'dark' : 'light'; }
        }
        if (window.matchMedia) {
            var mq = window.matchMedia('(prefers-color-scheme: dark)');
            if (mq.addEventListener) { mq.addEventListener('change', syncScheme); }
            else if (mq.addListener) { mq.addListener(syncScheme); }
        }
        if (window.MutationObserver) {
            // Theme toggles live on different elements per site (html, body, a room wrapper),
            // so watch attribute changes on every ancestor and re-measure the surface.
            var pending = false;
            var mo = new MutationObserver(function () {
                if (pending) { return; }
                pending = true;
                window.setTimeout(function () { pending = false; syncScheme(); }, 0);
            });
            for (var anc = container; anc && anc.nodeType === 1; anc = anc.parentElement) {
                mo.observe(anc, { attributes: true });
            }
        }

        // Accessible toolbar: -10s, +10s, speed select, copy timestamp link
        var bar = document.createElement('div');
        bar.className = 'rr-audio__bar';

        function seekBy(delta) {
            var dur = isFinite(audio.duration) ? audio.duration : Infinity;
            audio.currentTime = Math.max(0, Math.min(dur, (audio.currentTime || 0) + delta));
        }

        var backBtn = document.createElement('button');
        backBtn.type = 'button';
        backBtn.className = 'rr-audio__btn';
        backBtn.textContent = R.msg('audioBack10', '−10s');
        backBtn.setAttribute('aria-label', R.msg('audioBack10Label', 'Rewind 10 seconds'));
        backBtn.addEventListener('click', function () { seekBy(-10); });
        bar.appendChild(backBtn);

        var fwdBtn = document.createElement('button');
        fwdBtn.type = 'button';
        fwdBtn.className = 'rr-audio__btn';
        fwdBtn.textContent = R.msg('audioFwd10', '+10s');
        fwdBtn.setAttribute('aria-label', R.msg('audioFwd10Label', 'Forward 10 seconds'));
        fwdBtn.addEventListener('click', function () { seekBy(10); });
        bar.appendChild(fwdBtn);

        var rateLabel = document.createElement('label');
        rateLabel.className = 'rr-audio__rate-label';
        rateLabel.appendChild(document.createTextNode(R.msg('audioSpeed', 'Speed')));
        var rateSelect = document.createElement('select');
        rateSelect.className = 'rr-audio__rate';
        rateSelect.setAttribute('aria-label', R.msg('audioSpeedLabel', 'Playback speed'));
        for (var i = 0; i < SPEEDS.length; i++) {
            var opt = document.createElement('option');
            opt.value = String(SPEEDS[i]);
            opt.textContent = SPEEDS[i] + '×';
            if (SPEEDS[i] === 1) { opt.selected = true; }
            rateSelect.appendChild(opt);
        }
        rateSelect.addEventListener('change', function () {
            audio.playbackRate = parseFloat(rateSelect.value) || 1;
        });
        rateLabel.appendChild(rateSelect);
        bar.appendChild(rateLabel);

        if (R.canCopy()) {
            var citeBtn = document.createElement('button');
            citeBtn.type = 'button';
            citeBtn.className = 'rr-audio__btn';
            citeBtn.setAttribute('data-audio-copy-time', '');
            citeBtn.textContent = R.msg('audioCopyTime', 'Copy timestamp link');
            citeBtn.addEventListener('click', function () {
                var sec = Math.floor(audio.currentTime || 0);
                var base = window.location.href.split('#')[0];
                var url = base + '#t=' + sec;
                R.copyText(url).then(function (ok) {
                    R.setStatus(container, ok
                        ? R.msg('audioTimeCopied', 'Copied link at ') + formatTime(sec)
                        : R.msg('copyFailed', 'Could not copy link.'));
                });
            });
            bar.appendChild(citeBtn);
        }

        wrap.appendChild(bar);

        audio.addEventListener('loadedmetadata', function () {
            if (pendingSeek !== null) { applySeek(pendingSeek); }
            if (syncWave) { syncWave(); }
        });
        audio.addEventListener('timeupdate', function () { if (syncWave) { syncWave(); } });
        audio.addEventListener('seeked', function () { if (syncWave) { syncWave(); } });
        audio.addEventListener('ended', function () { if (syncWave) { syncWave(); } });
        window.addEventListener('hashchange', function () {
            applySeek(parseTimeHash(window.location.hash));
            if (syncWave) { syncWave(); }
        });

        audio.addEventListener('error', function () {
            if (wrap.parentNode) { wrap.parentNode.removeChild(wrap); }
            R.fail(container, R.msg('audioLoadFailed', 'The audio player could not load this recording. Use the open or download buttons.'));
        });

        // Optional synced transcript sidecar
        if (ctx.transcriptUrl) {
            var notice = document.createElement('p');
            notice.className = 'rr-audio__notice';
            notice.textContent = R.msg('audioTranscriptNotice', 'Machine transcript. Check quotes against the audio.');
            wrap.appendChild(notice);

            fetch(ctx.transcriptUrl, { credentials: 'same-origin' })
                .then(function (r) {
                    if (!r.ok) { throw new Error('HTTP ' + r.status); }
                    return readCappedText(r, MAX_TRANSCRIPT_SIZE);
                })
                .then(function (raw) {
                    var data = JSON.parse(raw);
                    var segs = Array.isArray(data) ? data : (Array.isArray(data && data.segments) ? data.segments : []);
                    if (!segs.length) { return; }
                    if (data && data.verified_by) {
                        notice.textContent = R.msg('audioTranscriptVerified', 'Human-reviewed transcript. Check quotes against the audio.');
                    }
                    var list = document.createElement('ol');
                    list.className = 'rr-audio__transcript';
                    list.setAttribute('aria-label', R.msg('audioTranscriptLabel', 'Timestamped transcript'));
                    var items = [];
                    var syncTranscript = null;
                    for (var k = 0; k < segs.length; k++) {
                        (function (seg) {
                            var start = Number(seg.start) || 0;
                            var end = Number(seg.end);
                            if (!isFinite(end) || end < start) { end = start; }
                            var li = document.createElement('li');
                            li.className = 'rr-audio__seg';
                            var btn = document.createElement('button');
                            btn.type = 'button';
                            btn.className = 'rr-audio__seg-btn';
                            btn.setAttribute('data-start', String(start));
                            btn.textContent = formatTime(start);
                            btn.setAttribute('aria-label', 'Jump to ' + formatTime(start));
                            btn.addEventListener('click', function () {
                                applySeek(start);
                                if (syncTranscript) { syncTranscript(start); }
                                if (typeof audio.play === 'function') {
                                    var p = audio.play();
                                    if (p && typeof p.catch === 'function') { p.catch(function () {}); }
                                }
                            });
                            var body = document.createElement('span');
                            body.className = 'rr-audio__seg-body';
                            if (seg.speaker) {
                                var sp = document.createElement('span');
                                sp.className = 'rr-audio__speaker';
                                sp.textContent = String(seg.speaker) + ':';
                                body.appendChild(sp);
                            }
                            body.appendChild(document.createTextNode(String(seg.text || '')));
                            li.appendChild(btn);
                            li.appendChild(body);
                            list.appendChild(li);
                            items.push({ li: li, start: start, end: end });
                        })(segs[k]);
                    }
                    wrap.appendChild(list);

                    var manualUntil = 0;
                    var markManual = function () { manualUntil = Date.now() + 5000; };
                    list.addEventListener('wheel', markManual, { passive: true });
                    list.addEventListener('touchmove', markManual, { passive: true });
                    list.addEventListener('keydown', markManual);
                    var keepInList = function (li) {
                        if (Date.now() < manualUntil || list.scrollHeight <= list.clientHeight) { return; }
                        var top = li.offsetTop;
                        var bottom = top + li.offsetHeight;
                        var target = null;
                        if (top < list.scrollTop) { target = top; }
                        else if (bottom > list.scrollTop + list.clientHeight) { target = bottom - list.clientHeight; }
                        if (target === null) { return; }
                        if (list.scrollTo && !prefersReducedMotion()) { list.scrollTo({ top: target, behavior: 'smooth' }); }
                        else { list.scrollTop = target; }
                    };

                    var activeIdx = -1;
                    syncTranscript = function (overrideTime) {
                        var t = (typeof overrideTime === 'number' && isFinite(overrideTime)) ? overrideTime : (audio.currentTime || 0);
                        var found = -1;
                        for (var j = 0; j < items.length; j++) {
                            var inSeg = t >= items[j].start && (
                                t < items[j].end
                                || j === items.length - 1
                                || (items[j].end === items[j].start && t === items[j].start)
                            );
                            if (inSeg) {
                                found = j;
                                break;
                            }
                        }
                        if (found !== activeIdx) {
                            if (activeIdx >= 0) { items[activeIdx].li.removeAttribute('aria-current'); }
                            if (found >= 0) {
                                items[found].li.setAttribute('aria-current', 'true');
                                keepInList(items[found].li);
                            }
                            activeIdx = found;
                        }
                    };
                    audio.addEventListener('timeupdate', function () { syncTranscript(); });
                    audio.addEventListener('seeked', function () { syncTranscript(); });
                    if ((audio.currentTime || 0) > 0) { syncTranscript(); }
                })
                .catch(function () {
                    // Transcript sidecar failure must not break audio playback.
                    R.setStatus(container, R.msg('audioTranscriptUnavailable', 'Synced transcript could not be loaded; audio playback is still available.'));
                });
        }

        var status = container.querySelector('[data-reader-status]');
        container.insertBefore(wrap, status || null);
        syncScheme();
        R.setStatus(container, '');
        R.emit(container, 'ready', { total: 1 });
    }

    window.RRReader.register({ id: 'audio', accepts: accepts, mount: mount });
})();
