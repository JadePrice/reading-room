(function (root) {
  "use strict";
  // Generous search (pack search_generous): what the finder does when the strict search,
  // every word required, finds too little. Shipped with room-search.js only when the pack
  // turns it on, and used by it alone. Everything runs here, in the browser: no request
  // beyond the room's own Pagefind index and its vocabulary file, and no logging.
  //
  //   tier 0  strict: the finder's own search, as it always was. At least `minStrict`
  //           hits and the search stops here.
  //   tier 1  filler: drop question and filler words (FILLER below) and run strict again.
  //   tier 2  partial: one search per remaining word (and per civic synonym phrase of it),
  //           then rank by how many of the query's words a record matches, then by its best
  //           Pagefind score. A partial hit never ranks above a strict one.
  //   tier 3  fuzzy: a word that finds nothing is corrected against the room's vocabulary
  //           (search-vocab.json, built from the room's own public text) by edit distance,
  //           and tiers 1 and 2 run again with the corrected word.
  //
  // The orchestrator `run` takes everything it needs as functions (see run), so it holds no
  // Pagefind or page code and can be tested alone. Each result it handles is
  // { key, score, r }: key = the record (its slug), r = whatever the page lists.

  // Words that make a question a question and carry no subject of their own. No civic
  // nouns (city, state, county, police, pay, cost, contract, email, ...): those are the
  // subject. Documented in roomkit/README.md; one place to change it.
  var FILLER = ("how much many what whats which who whom whose when where why did does do is are was were " +
    "be been has have had can could would should will the a an of for about any all show find me my to in " +
    "on at by with from there that this these those and or tell get give list please i we you it its our us").split(" ");
  var FILLER_SET = {};
  FILLER.forEach(function (w) { FILLER_SET[w] = 1; });

  function stripFiller(words) {
    var kept = words.filter(function (w) { return !FILLER_SET[w]; });
    // A query of nothing but filler keeps its words: there is nothing better to search.
    return kept.length ? kept : words.slice();
  }

  // A correction replaces a word that has some hits only if it finds this many times as many.
  var FAR = 3;

  // Edits a word may be from a vocabulary term: none under 4 letters, 1 for 4 to 7, 2 for 8+.
  function maxEdits(n) { return n < 4 ? 0 : (n < 8 ? 1 : 2); }

  // Damerau-Levenshtein distance, the optimal string alignment form: insert, delete,
  // substitute, or swap two neighbors, each one edit.
  function distance(a, b) {
    var i, j, la = a.length, lb = b.length, d = [];
    for (i = 0; i <= la; i++) { d[i] = [i]; }
    for (j = 1; j <= lb; j++) { d[0][j] = j; }
    for (i = 1; i <= la; i++) {
      for (j = 1; j <= lb; j++) {
        var c = a.charAt(i - 1) === b.charAt(j - 1) ? 0 : 1;
        d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + c);
        if (i > 1 && j > 1 && a.charAt(i - 1) === b.charAt(j - 2) && a.charAt(i - 2) === b.charAt(j - 1)) {
          d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
        }
      }
    }
    return d[la][lb];
  }

  // The vocabulary term nearest `word` within maxEdits, the more frequent on a tie
  // (terms arrive most frequent first), or null. A word the vocabulary holds is not wrong.
  function correct(word, vocab) {
    var k = maxEdits(word.length), best = null, bestD = 99, terms = vocab && vocab.terms;
    if (!k || !terms) { return null; }
    for (var i = 0; i < terms.length; i++) {
      var t = terms[i];
      if (t === word) { return null; }
      if (Math.abs(t.length - word.length) > k) { continue; }
      var d = distance(word, t);
      if (d <= k && d < bestD) { best = t; bestD = d; }
    }
    return best;
  }

  // Merge per-word result lists. Records matching more of the words come first, then the
  // higher best score, then the order they were found in.
  function coordinate(lists) {
    var by = {}, n = 0;
    lists.forEach(function (list) {
      var here = {};
      list.forEach(function (e) {
        var c = by[e.key];
        if (!c) { c = by[e.key] = { e: e, words: 0, best: e.score || 0, at: n++ }; }
        if (!here[e.key]) { here[e.key] = 1; c.words += 1; }
        if ((e.score || 0) > c.best) { c.best = e.score || 0; }
      });
    });
    return Object.keys(by).map(function (k) { return by[k]; })
      .sort(function (a, b) { return (b.words - a.words) || (b.best - a.best) || (a.at - b.at); })
      .map(function (c) { return { e: c.e, words: c.words, best: c.best }; });
  }

  function distinct(list) {
    var seen = {};
    return list.filter(function (w) { if (seen[w]) { return false; } seen[w] = 1; return true; });
  }

  // The query as typed, each corrected word put right (whole words, any case).
  function respell(text, corrections) {
    var out = text;
    corrections.forEach(function (c) {
      out = out.replace(new RegExp("(^|[^\\p{L}\\p{N}])" + c.from + "(?=$|[^\\p{L}\\p{N}])", "giu"), "$1" + c.to);
    });
    return out;
  }

  // o.words        the query's words (tokens)
  // o.minStrict    stop at tier 0 with at least this many hits
  // o.maxTier      0..3 (default 3): the highest tier to use, for measuring one tier at a time
  // o.hasFilters   true when facet filters are set (a word with no hit under a filter may
  //                still be a real word; o.exists asks without them)
  // o.strict()     Promise of tier 0's results, as the finder always lists them
  // o.search(q)    Promise of the results for words q (all required), under the filters
  // o.exists(w)    Promise of true when any record holds w, filters aside
  // o.vocab()      Promise of the vocabulary {terms, freq, civic} or null
  // o.tokens(s)    words of a synonym phrase, as the query's own are read
  // Resolves { entries, info }: the results in order, and what happened for the notice.
  async function run(o) {
    var maxTier = o.maxTier == null ? 3 : o.maxTier, words = o.words || [];
    var out = [], seen = {};
    var info = { tier: 0, strict: 0, shown: [], corrections: [] };
    function add(list) {
      var n = 0;
      list.forEach(function (e) { if (!seen[e.key]) { seen[e.key] = 1; out.push(e); n++; } });
      return n;
    }
    var done = function () { return { entries: out, info: info }; };
    var s0 = await o.strict();
    add(s0);
    info.strict = s0.length;
    info.loose = s0.filter(function (e) { return !!e.loose; }).length;
    info.tight = s0.length - info.loose;
    if (out.length >= o.minStrict || maxTier < 1 || !words.length) { return done(); }

    var content = stripFiller(words);
    if (content.length < words.length) {
      if (add(await o.search(content.join(" ")))) { info.tier = 1; info.shown = content; }
      if (out.length >= o.minStrict) { return done(); }
    }
    if (maxTier < 2) { return done(); }

    var vocab = await o.vocab();
    var civic = (vocab && vocab.civic) || {};
    var uniq = distinct(content);
    async function wordHits(w) {
      var list = await o.search(w);
      var phrases = Object.prototype.hasOwnProperty.call(civic, w) ? civic[w] : [];
      for (var i = 0; i < phrases.length; i++) {
        var q = o.tokens(phrases[i]).join(" ");
        if (q) { list = list.concat(await o.search(q)); }
      }
      return list;
    }
    var lists = [];
    for (var i = 0; i < uniq.length; i++) { lists.push(await wordHits(uniq[i])); }

    var used = content;
    if (maxTier >= 3 && vocab) {
      // A word is corrected when it finds nothing, or when its correction (a word the room's
      // vocabulary holds) finds far more: Pagefind itself matches a few loose hits for many
      // typos ("helth" finds 2 records, "health" 160), so zero hits alone would miss them.
      var fix = {}, fixed = {};
      for (var j = 0; j < uniq.length; j++) {
        var c = correct(uniq[j], vocab);
        if (!c) { continue; }
        if (lists[j].length) {
          var more = await wordHits(c);
          if (more.length < FAR * lists[j].length) { continue; }
          fixed[c] = more;
        } else if (o.hasFilters && await o.exists(uniq[j])) { continue; }
        fix[uniq[j]] = c;
      }
      var from = Object.keys(fix);
      if (from.length) {
        used = content.map(function (w) { return fix[w] || w; });
        var before = out.length;
        add(await o.search(used.join(" ")));
        for (var k = 0; k < uniq.length; k++) {
          if (fix[uniq[k]]) { lists[k] = lists[k].concat(fixed[fix[uniq[k]]] || await wordHits(fix[uniq[k]])); }
        }
        info.corrections = from.map(function (w) { return { from: w, to: fix[w] }; });
        if (out.length > before) { info.tier = 3; info.shown = used; }
      }
    }
    if (out.length >= o.minStrict && info.tier === 3) { return done(); }

    if (add(coordinate(lists).map(function (c) { return c.e; }))) {
      info.tier = info.corrections.length ? 3 : 2;
      info.shown = used;
    }
    if (info.tier < 3) { info.corrections = []; }
    return done();
  }

  // The notice above the results, as parts: a string is text, {q, text} a link that runs
  // search q. Plain words; the corrected query is offered, never applied silently.
  function message(info, text) {
    if (!info) { return []; }
    if (!info.tier) {
      if (!info.loose) { return []; }
      var l = info.loose;
      return [
        l + (info.tight ? " more" : "") + " record" + (l === 1 ? " mentions" : "s mention") +
        " these words, far apart in the text."
      ];
    }
    var s = info.strict;
    var parts = [s === 0 ? "No exact matches." : "Only " + s + " exact match" + (s === 1 ? "" : "es") + ", listed first."];
    var shown = info.shown.join(" ");
    if (info.tier === 2) {
      parts.push(" Showing records with some of: " + shown + ", most matching words first.");
    } else {
      parts.push(" Showing close matches for: " + shown + ".");
    }
    if (info.corrections.length) {
      var fixed = respell(text, info.corrections);
      parts.push(" Did you mean ", { q: fixed, text: fixed }, "?");
    }
    return parts;
  }

  root.roomSearchTiers = {
    FILLER: FILLER, stripFiller: stripFiller, maxEdits: maxEdits, distance: distance, correct: correct,
    coordinate: coordinate, respell: respell, run: run, message: message
  };
  if (typeof module !== "undefined" && module.exports) { module.exports = root.roomSearchTiers; }
}(typeof window !== "undefined" ? window : globalThis));
