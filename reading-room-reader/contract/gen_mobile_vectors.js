#!/usr/bin/env node
// Golden vectors for the glass-government-mobile app's reader port.
//
// The app reimplements a few pieces of this engine's logic natively (search
// over page texts, CSV/TSV parsing, two-page spread pairing, the cite
// fallback wording). This script runs THIS engine's own code over fixed
// inputs and writes the outputs to mobile-vectors.json. The app's tests
// assert byte-identical results against that file, and the app's
// CONTRACT_LOCK.json pins its hash, so an engine change that moves an answer
// shows up as drift in the app instead of a silent difference.
//
//   node reading-room-reader/contract/gen_mobile_vectors.js          # write
//   node reading-room-reader/contract/gen_mobile_vectors.js --check  # exit 1 if stale
//
// searchPages is public on window.RRReader. parseDelimited (table module) and
// spreadPagesFor (pdf module) are private, so their source is cut out of the
// module by name and evaluated; if either is renamed this script fails loudly.
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.join(__dirname, '..');
const SRC = path.join(ROOT, 'src');
const OUT = path.join(__dirname, 'mobile-vectors.json');

function read(rel) {
    return fs.readFileSync(path.join(SRC, rel), 'utf8');
}

function loadEngine() {
    const document = {
        readyState: 'complete',
        addEventListener() {},
        querySelectorAll() { return []; },
        getElementById() { return null; },
    };
    const window = {};
    const ctx = vm.createContext({ window, document, console });
    vm.runInContext(read('rr-reader.js'), ctx, { filename: 'rr-reader.js' });
    if (!window.RRReader || typeof window.RRReader.searchPages !== 'function') {
        throw new Error('rr-reader.js did not expose RRReader.searchPages');
    }
    return { api: window.RRReader, ctx };
}

// Cut `function <name>(...) { ... }` out of a source file by brace counting.
function cutFunction(source, name, file) {
    const start = source.indexOf('function ' + name + '(');
    if (start < 0) { throw new Error(file + ': function ' + name + ' not found'); }
    let depth = 0;
    let i = source.indexOf('{', start);
    for (; i < source.length; i++) {
        const ch = source[i];
        if (ch === '{') { depth++; }
        else if (ch === '}') { depth--; if (depth === 0) { return source.slice(start, i + 1); } }
    }
    throw new Error(file + ': unbalanced braces in ' + name);
}

function messageAfter(source, needle, file) {
    const at = source.indexOf(needle);
    if (at < 0) { throw new Error(file + ': message not found: ' + needle); }
    return needle;
}

function build() {
    const { api, ctx } = loadEngine();
    const table = read('modules/rr-reader-table.js');
    const pdf = read('modules/rr-reader-pdf.js');

    const parseDelimited = vm.runInContext('(' + cutFunction(table, 'parseDelimited', 'rr-reader-table.js') + ')', ctx);
    const spreadSrc = cutFunction(pdf, 'spreadPagesFor', 'rr-reader-pdf.js');
    function pairing(n, total, book) {
        const fn = vm.runInContext(
            '(function (pdfDoc, features) { function effectiveMode() { return "spread"; } return ' + spreadSrc + '; })',
            ctx,
        )({ numPages: total }, { bookPairing: book });
        return fn(n);
    }

    const pages = [
        { n: 1, text: 'Agreement between the City of Example and Flock Safety for automated license plate readers.' },
        { n: 2, text: 'The vendor retains data for 30 days. Data retention is governed by section 4.2.' },
        { n: 3, text: 'The clerk sent three screenshots; the council president sent corrected ones.' },
        { n: 4, text: '' },
        { n: 5, text: 'Política de retención: los datos se eliminan después de 30 días. Über die Speicherung.' },
        { n: 6, text: 'Line one\nline two   with   spaces\tand a tab. ' + 'x'.repeat(300) + ' retention at the end.' },
        { n: 7, text: 'Pre-retention review; nonretention clause; RETENTION in capitals.' },
    ];
    const queries = [
        'retention', 'data retention', 'Flock Safety', 'flock contract', 'ret', 're', '30 days',
        'retención', 'über', 'speicherung', 'council president screenshots', 'zzz-no-match', '',
        '   ', 'section 4.2', 'a b c d e f g h i j retention', 'RETENTION',
    ];
    const search = [];
    for (const q of queries) {
        search.push({ query: q, limit: 50, result: api.searchPages(pages, q, 50) });
    }
    search.push({ query: 'retention', limit: 1, result: api.searchPages(pages, 'retention', 1) });
    search.push({ query: 'retention', limit: 0, result: api.searchPages(pages, 'retention', 0) });

    const csvInputs = [
        ['simple', 'a,b,c\n1,2,3\n', null],
        ['quoted comma and doubled quote', 'name,note\n"Smith, J.","said ""no"""\n', null],
        ['embedded newline', 'id,text\n1,"line one\nline two"\n2,plain\n', null],
        ['crlf', 'a,b\r\n1,2\r\n3,4\r\n', null],
        ['tab autodetect', 'col1\tcol2\tcol3\nx\ty\tz\n', null],
        ['comma wins tie', 'a,b\tc\n1,2\t3\n', null],
        ['empty fields', ',,\n1,,3\n', null],
        ['no trailing newline', 'a,b\n1,2', null],
        ['explicit tsv', 'a,b\tc\n', '\t'],
        ['blank last line kept off', 'a\n\n', null],
        ['unicode', 'ciudad,año\nExample,2026\n', null],
    ];
    const csv = csvInputs.map(([name, text, delimiter]) => {
        const r = parseDelimited(text, delimiter);
        return { name, text, delimiter, rows: r.rows, detected: r.delimiter };
    });

    const spread = [];
    for (const book of [false, true]) {
        for (let total = 1; total <= 6; total++) {
            for (let n = 1; n <= total; n++) {
                spread.push({ pairing: book ? 'book' : 'record', total, n, pages: pairing(n, total, book) });
            }
        }
    }

    const messages = {
        cite_page_fallback: messageAfter(pdf, 'The exact passage could not be resolved here; this cites the page.', 'rr-reader-pdf.js'),
        cite_unresolved: messageAfter(pdf, 'This passage could not be resolved, so no citation is offered.', 'rr-reader-pdf.js'),
    };

    return {
        engine_version: api.version,
        generated_by: 'reading-room-reader/contract/gen_mobile_vectors.js',
        search: { pages, cases: search },
        csv,
        spread,
        messages,
        limits: { search_default_limit: 50, search_max_limit: 200, spread_min_width: 760 },
    };
}

function render(obj) {
    return JSON.stringify(obj, null, 1) + '\n';
}

const text = render(build());
if (process.argv.includes('--check')) {
    const current = fs.existsSync(OUT) ? fs.readFileSync(OUT, 'utf8') : '';
    if (current !== text) {
        process.stderr.write('mobile-vectors.json is stale: run node reading-room-reader/contract/gen_mobile_vectors.js\n');
        process.exit(1);
    }
    process.stdout.write('mobile-vectors.json is current\n');
} else {
    fs.writeFileSync(OUT, text);
    process.stdout.write('wrote ' + path.relative(process.cwd(), OUT) + '\n');
}
