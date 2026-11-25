'use strict';
/* leggi_dati: read the files people actually have (CSV/TSV exports, logs with timestamps).

Provided by Earendel to every Node project that reads a person's files. Node built-ins only.
The Node version of leggi_dati.py: same answers on the same inputs (tests/test_leggi_dati_parity.py).

    const {loadTable, findColumn, parseDate, parseTime, parseDuration, parseNumber} = require('./leggi_dati');

    const [header, rows] = loadTable('export.csv');        // delimiter and header detected
    const when = findColumn(header, 'date');                // 'Data', 'Timestamp', 'Giorno', 'Data e ora'...
    const value = findColumn(header, 'temperatura', 'temp'); // words matched after normalising names
    for (const row of rows) {
      const moment = parseDate(row[when]);                  // many formats: a Date in local time, or null
      const start = parseTime('9:05');                      // {hour, minute, second} or null
      const reading = parseNumber(row[value]);              // '1.234,5', '1234.5', '-12,30 €' -> number or null
      const took = parseDuration('1:07:05');                // seconds: '33:42', '1h05', '45' (minutes), 'PT1H2M'
    }

Semantic groups make common columns findable whatever their language or spelling:
findColumn(header, 'date') also matches data, giorno, timestamp, ora, time, datetime, quando;
findColumn(header, 'name') matches nome, cliente, pagato da, paid by...; also amount, description,
category, duration. parseNumber never turns a time ('33:42') or a date into a number: it returns null.
*/
const fs = require('node:fs');

const GROUPS = {
  date: ['date', 'data', 'giorno', 'day', 'timestamp', 'datetime', 'time', 'ora', 'quando',
         'data e ora', 'data operazione', 'data valuta', 'dataora'],
  amount: ['importo', 'amount', 'valore', 'value', 'totale', 'total', 'prezzo', 'price', 'incasso',
           'spesa', 'euro', 'eur'],
  name: ['nome', 'name', 'dipendente', 'persona', 'cliente', 'customer', 'client', 'contatto', 'utente', 'user',
         'pagato da', 'chi ha pagato', 'paid by', 'payer'],
  description: ['descrizione', 'description', 'causale', 'dettaglio', 'note', 'memo'],
  duration: ['durata', 'duration', 'tempo', 'tempo totale', 'moving time', 'elapsed time', 'elapsed',
             'tempo di movimento', 'tempo trascorso', 'time'],
  category: ['categoria', 'category', 'tipo', 'type', 'classe', 'class', 'label', 'etichetta'],
};

const DATE_FORMATS = [
  '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M', '%Y-%m-%d',
  '%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M', '%d/%m/%Y', '%d-%m-%Y %H:%M:%S', '%d-%m-%Y %H:%M', '%d-%m-%Y',
  '%d.%m.%Y %H:%M:%S', '%d.%m.%Y %H:%M', '%d.%m.%Y', '%d/%m/%y %H:%M', '%d/%m/%y',
  '%Y/%m/%d %H:%M:%S', '%Y/%m/%d %H:%M', '%Y/%m/%d',
];

// Python's whitespace (str.strip, re \s): JavaScript's \s and trim() also take the BOM, Python does not.
const WS = '[\\t\\n\\v\\f\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]';
const STRIP = new RegExp(`^${WS}+|${WS}+$`, 'g');
const strip = (text) => String(text).replace(STRIP, '');
const count = (text, part) => text.split(part).length - 1;

/** 'Temp. Max (°C)' -> 'temp max c'; accents and punctuation removed, lower case. */
function normalise(name) {
  const text = String(name).normalize('NFKD').replace(/[^\x00-\x7f]/g, '').toLowerCase();
  return (text.match(/[a-z0-9]+/g) || []).join(' ');
}

/** Index of the best column for any of the words (or semantic groups: date, amount, name,
 * description, category, duration), comparing normalised names. Exact name beats a name that starts
 * with the word, which beats a name that only contains it; a date column is chosen only when a date
 * is asked for ('Data lettura' is the date, 'Lettura contatore' the reading). null if no match. */
function findColumn(header, ...words) {
  const names = Array.from(header, normalise);
  let wanted = [];
  for (const word of words) {
    const key = normalise(word);
    wanted.push(...(Object.hasOwn(GROUPS, key) ? GROUPS[key] : [key]));
    if (!wanted.includes(key)) wanted.push(key);
  }
  wanted = wanted.map(normalise);
  const asksDate = wanted.some((w) => GROUPS.date.includes(w)) || words.some((w) => normalise(w) === 'date');
  const firstWords = ['data', 'date', 'giorno', 'timestamp', 'datetime', 'day'];
  const dateLike = new Set(names.flatMap((name, i) => (name && firstWords.includes(name.split(' ')[0]) ? [i] : [])));
  let best = null;
  let bestScore = 0;
  wanted.forEach((word, order) => names.forEach((name, index) => {
    if (!word || (dateLike.has(index) && !asksDate)) return;
    let score;
    if (name === word) score = 300;
    else if (name.startsWith(word)) score = 200;
    else if ((name ? name.split(' ') : []).includes(word) || (word.includes(' ') && name.includes(word))) score = 100;
    else return;
    score -= order; // earlier words in the call are preferred
    if (score > bestScore) [best, bestScore] = [index, score];
  }));
  return best;
}

// csv.Sniffer and csv.reader, as Python runs them for leggi_dati.py.
const WORD = '\\p{L}\\p{N}_';
const BODY = '(?:\\k<quote>{2}|(?!\\k<quote>).)*';
const QUOTE_PATTERNS = [
  `(?<delim>[^${WORD}\\n"'])(?<space> ?)(?<quote>["'])${BODY}\\k<quote>\\k<delim>`,
  `(?:^|\\n)(?<quote>["'])${BODY}\\k<quote>(?<delim>[^${WORD}\\n"'])(?<space> ?)`,
  `(?<delim>[^${WORD}\\n"'])(?<space> ?)(?<quote>["'])${BODY}\\k<quote>(?:$|\\n)`,
  `(?:^|\\n)(?<quote>["'])${BODY}\\k<quote>(?:$|\\n)`,
].map((source) => new RegExp(source, 'gmsu'));

function firstMax(map) {
  let best = null;
  for (const [key, value] of map) if (best === null || value > map.get(best)) best = key;
  return best;
}

function guessQuoteAndDelimiter(data, delimiters) {
  let matches = [];
  for (const regexp of QUOTE_PATTERNS) {
    matches = [...data.matchAll(regexp)].map((m) => m.groups);
    if (matches.length) break;
  }
  if (!matches.length) return ['', false, '', false];
  const quotes = new Map();
  const delims = new Map();
  let spaces = 0;
  for (const m of matches) {
    if (m.quote) quotes.set(m.quote, (quotes.get(m.quote) || 0) + 1);
    if (m.delim === undefined) continue;
    if (m.delim && delimiters.includes(m.delim)) delims.set(m.delim, (delims.get(m.delim) || 0) + 1);
    if (m.space) spaces += 1;
  }
  const quote = firstMax(quotes);
  if (!delims.size) return [quote, false, '', false];
  const delim = firstMax(delims);
  const esc = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const field = new RegExp(`(?:(?<=${esc(delim)})|^)${delim !== ' ' ? ' *' : ''}${quote}` +
                           `((?:${quote}${quote}|[^${quote}])*)${quote}(?:${esc(delim)}|$)`, 'gm');
  const doublequote = [...data.matchAll(field)].some((m) => m[1].includes(quote + quote));
  return [quote, doublequote, delim, delims.get(delim) === spaces];
}

function guessDelimiter(sample, delimiters) {
  const data = sample.split('\n').filter(Boolean);
  const chunkLength = Math.min(10, data.length);
  const frequency = new Map(); // char -> Map(count per line -> lines with that count)
  const modes = new Map();
  const delims = new Map();
  const skipsSpace = (d) => count(data[0], d) === count(data[0], d + ' ');
  let iteration = 0;
  let lines = 0;
  for (let start = 0, end = chunkLength; start < data.length; start = end, end += chunkLength) {
    iteration += 1;
    for (const line of data.slice(start, end)) {
      lines += 1;
      const counts = new Map();
      for (const char of line) if (delimiters.includes(char)) counts.set(char, (counts.get(char) || 0) + 1);
      for (const [char, n] of counts) {
        if (!frequency.has(char)) frequency.set(char, new Map());
        frequency.get(char).set(n, (frequency.get(char).get(n) || 0) + 1);
      }
    }
    for (const [char, counts] of frequency) {
      const items = [...counts.entries()];
      const missed = lines - items.reduce((sum, item) => sum + item[1], 0);
      if (missed) items.push([0, missed]);
      if (items.length === 1) { modes.set(char, items[0]); continue; }
      let best = 0;
      items.forEach((item, i) => { if (item[1] > items[best][1]) best = i; });
      const [mode] = items.splice(best, 1);
      modes.set(char, [mode[0], mode[1] - items.reduce((sum, item) => sum + item[1], 0)]);
    }
    const total = Math.min(chunkLength * iteration, data.length);
    for (let consistency = 1.0; delims.size === 0 && consistency >= 0.9; consistency -= 0.01) {
      for (const [char, v] of modes) if (v[0] > 0 && v[1] > 0 && v[1] / total >= consistency) delims.set(char, v);
    }
    if (delims.size === 1) {
      const delim = [...delims.keys()][0];
      return [delim, skipsSpace(delim)];
    }
  }
  const preferred = [',', '\t', ';', ' ', ':'].find((d) => delims.has(d));
  return preferred ? [preferred, skipsSpace(preferred)] : ['', false];
}

function sniff(sample, delimiters) {
  sample = sample.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  let [quotechar, doublequote, delimiter, skipinitialspace] = guessQuoteAndDelimiter(sample, delimiters);
  if (!delimiter) [delimiter, skipinitialspace] = guessDelimiter(sample, delimiters);
  if (!delimiter) return null;
  return {delimiter, quotechar: quotechar || '"', doublequote, skipinitialspace};
}

const EXCEL = {delimiter: ',', quotechar: '"', doublequote: true, skipinitialspace: false};

function readCsv(text, dialect) {
  const {delimiter, quotechar, doublequote, skipinitialspace} = dialect;
  const EOL = null;
  const rows = [];
  let fields = [];
  let field = '';
  let state = 'start_record';
  const save = () => { fields.push(field); field = ''; };
  const endOrNewline = (c) => { save(); state = c === EOL ? 'start_record' : 'eat_crnl'; };
  const step = (c) => {
    const newline = c === '\n' || c === '\r';
    switch (state) {
      case 'start_record':
        if (c === EOL) return;
        if (newline) { state = 'eat_crnl'; return; }
        state = 'start_field';
        // falls through
      case 'start_field':
        if (newline || c === EOL) endOrNewline(c);
        else if (c === quotechar) state = 'in_quoted_field';
        else if (c === ' ' && skipinitialspace) { /* spaces at the start of a field are skipped */ }
        else if (c === delimiter) save();
        else { field += c; state = 'in_field'; }
        return;
      case 'in_field':
        if (newline || c === EOL) endOrNewline(c);
        else if (c === delimiter) { save(); state = 'start_field'; }
        else field += c;
        return;
      case 'in_quoted_field':
        if (c === EOL) return;
        if (c === quotechar) state = doublequote ? 'quote_in_quoted_field' : 'in_field';
        else field += c;
        return;
      case 'quote_in_quoted_field':
        if (c === quotechar) { field += c; state = 'in_quoted_field'; }
        else if (c === delimiter) { save(); state = 'start_field'; }
        else if (newline || c === EOL) endOrNewline(c);
        else { field += c; state = 'in_field'; }
        return;
      default: // eat_crnl
        if (c === EOL) state = 'start_record';
        else if (!newline) throw new Error("new-line character seen in unquoted field");
    }
  };
  for (const line of text.split(/(?<=\r\n|\r(?!\n)|\n)/).filter(Boolean)) { // lines end at \n, \r\n or \r
    for (const c of line) step(c);
    step(EOL);
    if (state === 'start_record') { rows.push(fields); fields = []; }
  }
  if (field.length || state === 'in_quoted_field') { save(); rows.push(fields); }
  return rows;
}

function looksNumericOrDate(cell) {
  cell = strip(cell);
  return new RegExp(`^[-+]?[\\d.,]+${WS}*[€$%]?$`, 'u').test(cell) || parseDate(cell) !== null;
}

function isFile(path) {
  try { return fs.statSync(path).isFile(); } catch { return false; }
}

/** [header, rows] (also .header and .rows) from a path or text. Detects ; , tab or | delimiters,
 * skips blank lines, keeps quoted fields with commas. header is [] when the first row is data. */
function loadTable(source, encoding = 'utf-8') {
  let text = String(source);
  if (!text.includes('\n') && isFile(text)) {
    text = new TextDecoder(encoding, {fatal: true}).decode(fs.readFileSync(text)); // drops a BOM
  } else if (text.trim() && !text.includes('\n') && !/[;,\t|]/.test(text)) {
    // One line with no delimiter is a path, not data: say the file is missing.
    const error = new Error(`file non trovato: ${text}`);
    error.code = 'ENOENT';
    throw error;
  }
  const sample = Array.from(text.slice(0, 16384)).slice(0, 8192).join('');
  const dialect = sniff(sample, ';,\t|') || EXCEL;
  const rows = readCsv(text, dialect).filter((row) => row.some((cell) => strip(cell)));
  let result = [[], []];
  if (rows.length) {
    const first = rows[0];
    result = first.filter(looksNumericOrDate).length >= Math.max(1, Math.floor(first.length / 2))
      ? [[], rows] : [first.map(strip), rows.slice(1)];
  }
  result.header = result[0];
  result.rows = result[1];
  return result;
}

const DIRECTIVES = {
  d: '(3[0-1]|[1-2]\\d|0[1-9]|[1-9]| [1-9])', m: '(1[0-2]|0[1-9]|[1-9])', Y: '(\\d\\d\\d\\d)', y: '(\\d\\d)',
  H: '(2[0-3]|[0-1]\\d|\\d| \\d)', M: '([0-5]\\d|\\d)', S: '(6[0-1]|[0-5]\\d|\\d)',
};
// A strptime format as Python's _strptime matches it (fixed-format directives only).
function compileOne(format) {
  const order = [];
  const source = format.replace(/%(.)|(\s+)|([.^$*+?(){}[\]|\\])/g, (all, directive, space, special) => {
    if (directive) {
      if (!DIRECTIVES[directive]) throw new Error(`unsupported directive %${directive}`);
      order.push(directive);
      return DIRECTIVES[directive];
    }
    return space ? `${WS}+` : `\\${special}`;
  });
  return [new RegExp(`^${source}$`, 'iu'), order];
}

const COMPILED = DATE_FORMATS.map(compileOne);

function makeDate(year, month, day, hour = 0, minute = 0, second = 0, ms = 0) {
  const days = new Date(Date.UTC(2000, 0, 1));
  days.setUTCFullYear(year, month, 0);
  if (year < 1 || year > 9999 || month < 1 || month > 12 || day < 1 || day > days.getUTCDate()
      || hour > 23 || minute > 59 || second > 59) return null;
  const date = new Date(2000, 0, 1);
  date.setFullYear(year, month - 1, day);
  date.setHours(hour, minute, second, ms);
  return date;
}

// datetime.fromisoformat: calendar dates with an optional time and offset (the offset is dropped).
const ISO = /^(\d{4})(?:-(\d{2})-(\d{2})|(\d{2})(\d{2}))(?:[^\d\n](\d{2})(?::?(\d{2})(?::?(\d{2})(?:[.,](\d+))?)?)?(?:[+-]\d{2}(?::?\d{2}(?::?\d{2}(?:[.,]\d+)?)?)?)?)?$/;

function fromIso(text) {
  const m = ISO.exec(text);
  if (!m) return null;
  const [year, month, day, hour, minute, second] = [m[1], m[2] || m[4], m[3] || m[5], m[6], m[7], m[8]]
    .map((part) => Number(part || 0));
  const ms = Number((m[9] || '').slice(0, 3).padEnd(3, '0'));
  if (hour === 24 && minute === 0 && second === 0 && !Number(m[9] || 0)) {
    const date = makeDate(year, month, day);
    if (date) date.setDate(date.getDate() + 1);
    return date;
  }
  return makeDate(year, month, day, hour, minute, second, ms);
}

/** A Date (local time) for the many ways people write a date and time, or null. */
function parseDate(text, formats = null) {
  text = strip(text).replace(/Z/g, '');
  if (/T\d/.test(text)) text = text.replace(/[+-]\d{2}:?\d{2}$/, '');
  const compiled = formats ? formats.map(compileOne) : COMPILED;
  for (const [regexp, order] of compiled) {
    const m = regexp.exec(text);
    if (!m) continue;
    const parts = {d: 1, m: 1, Y: 1900, H: 0, M: 0, S: 0};
    order.forEach((key, i) => { parts[key] = Number(m[i + 1].trim()); });
    if (order.includes('y')) parts.Y = parts.y <= 68 ? 2000 + parts.y : 1900 + parts.y;
    const date = makeDate(parts.Y, parts.m, parts.d, parts.H, parts.M, parts.S);
    if (date) return date;
  }
  return fromIso(text);
}

/** {hour, minute, second} for '9:05', '09:05:30', '9.05', '9h05', or null. */
function parseTime(text) {
  const m = new RegExp(`^${WS}*(\\d{1,2})[:.h](\\d{2})(?::(\\d{2}))?${WS}*$`).exec(String(text));
  if (!m) return null;
  const [hour, minute, second] = [m[1], m[2], m[3] || 0].map(Number);
  if (hour > 23 || minute > 59 || second > 59) return null;
  return {hour, minute, second};
}

/** '1.234,50' '1,234.50' '1234,5' '-12,30 €' '(12.30)' -> number, or null.
 * null for a time or duration ('33:42') or a date: read those with parseDuration / parseDate. */
function parseNumber(text) {
  const raw = String(text);
  if (new RegExp(`\\d${WS}*[:/]${WS}*\\d`).test(raw) || new RegExp(`^${WS}*\\d{4}-\\d{1,2}-\\d{1,2}.*$`).test(raw)) {
    return null;
  }
  let cell = strip(raw).replace(/ /g, '').replace(/ /g, '');
  const negative = cell.startsWith('(') && cell.endsWith(')');
  cell = cell.replace(/[^\d,.\-+]/g, '');
  if (!/\d/.test(cell)) return null;
  if (cell.includes(',') && cell.includes('.')) {
    cell = cell.lastIndexOf(',') > cell.lastIndexOf('.') ? cell.replace(/\./g, '').replace(/,/g, '.') : cell.replace(/,/g, '');
  } else if (cell.includes(',')) {
    const whole = cell.slice(0, cell.lastIndexOf(','));
    const frac = cell.slice(cell.lastIndexOf(',') + 1);
    const thousands = frac.length === 3 && /^\d+$/.test(whole.replace(/^[-+]+/, '')) && count(cell, ',') > 1;
    cell = thousands ? cell.replace(/,/g, '') : cell.replace(/,/g, '.');
  }
  if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(cell)) return null;
  const value = Number(cell);
  return negative ? -Math.abs(value) : value;
}

const UNITS = {
  h: 3600, hr: 3600, hrs: 3600, hour: 3600, hours: 3600, ora: 3600, ore: 3600,
  m: 60, min: 60, mins: 60, minute: 60, minutes: 60, minuto: 60, minuti: 60, "'": 60,
  s: 1, sec: 1, secs: 1, second: 1, seconds: 1, secondo: 1, secondi: 1, '"': 1, "''": 1,
};
const NUM = '(\\d+(?:[.,]\\d+)?)';
const decimal = (text) => Number(text.replace(',', '.'));

/** Seconds for how apps and people write a duration, or null.
 * '1:07:05' and '33:42' (two parts are minutes:seconds; pass twoParts = 'hours' for hours:minutes),
 * '1h 05m', '1h05\'30"', '38 min', '3725 s', ISO 'PT1H2M3S', and a plain number, which is minutes ('52,5'). */
function parseDuration(text, twoParts = 'minutes') {
  const cell = strip(text).toLowerCase();
  if (!cell) return null;
  const iso = new RegExp(`^p(?:t)?(?:${NUM}h)?(?:${NUM}m)?(?:${NUM}s)?$`).exec(cell);
  if (iso && iso.slice(1).some(Boolean)) {
    const [h, m, s] = iso.slice(1).map((g) => decimal(g || '0'));
    return h * 3600 + m * 60 + s;
  }
  const clock = /^(\d+):(\d{1,2})(?::(\d{1,2}(?:[.,]\d+)?))?$/.exec(cell);
  if (clock) {
    const [, a, b, c] = clock;
    if (c !== undefined) return Number(a) * 3600 + Number(b) * 60 + decimal(c);
    return twoParts === 'hours' ? Number(a) * 3600 + Number(b) * 60 : Number(a) * 60 + Number(b);
  }
  const unit = `(hours|hour|hrs|hr|h|ore|ora|minutes|minute|minuti|minuto|mins|min|m|` +
               `seconds|second|secondi|secondo|secs|sec|s|''|'|")?`;
  const parts = [...cell.matchAll(new RegExp(`${NUM}${WS}*${unit}`, 'g'))].map((m) => [m[1], m[2] || '']);
  if (!parts.length || cell.replace(new RegExp(`[\\d.,:hmsinutecondoraexr'"]|${WS}`, 'g'), '')) return null;
  if (parts.length === 1 && !parts[0][1]) {
    const number = parseNumber(parts[0][0]);
    return number === null ? null : number * 60;
  }
  let total = 0;
  let last = null;
  for (let [number, name] of parts) {
    if (!name) { // '1h05' -> the bare number after hours is minutes, after minutes is seconds
      name = {3600: 'm', 60: 's'}[last];
      if (name === undefined) return null;
    }
    total += decimal(number) * UNITS[name];
    last = UNITS[name];
  }
  return total;
}

module.exports = {loadTable, findColumn, parseDate, parseTime, parseDuration, parseNumber, normalise};
