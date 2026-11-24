// The host's data helper for Node reads the files people actually have, like leggi_dati.py
// (same cases as tests/test_leggi_dati.py; tests/test_leggi_dati_parity.py compares the two).
const assert = require('node:assert/strict');
const path = require('node:path');
const {loadTable, findColumn, parseDate, parseTime, parseDuration, parseNumber, normalise} =
  require(path.join(__dirname, '..', 'scripts', 'developer-support', 'leggi_dati.js'));

const local = (...parts) => { const d = new Date(2000, 0, 1); d.setFullYear(parts[0], parts[1] - 1, parts[2]);
  d.setHours(parts[3] || 0, parts[4] || 0, parts[5] || 0, 0); return d.getTime(); };

// semicolon export with units and timestamp
{
  const [header, rows] = loadTable('Timestamp;Temperatura (°C);Umidità (%)\n20/10/2026 00:10;14,1;76,3\n\n');
  assert.deepEqual([findColumn(header, 'date'), findColumn(header, 'temperatura'), findColumn(header, 'umidita')], [0, 1, 2]);
  assert.equal(parseDate(rows[0][0]).getTime(), local(2026, 10, 20, 0, 10));
  assert.equal(parseNumber(rows[0][1]), 14.1);
}
// bank export: amount and category
{
  const [header, rows] = loadTable('Data operazione;Data valuta;Descrizione;Categoria;Importo (EUR)\n' +
                                   '01/07/2026;01/07/2026;POS;Ristoranti;-1.103,59\n');
  assert.deepEqual([findColumn(header, 'date'), findColumn(header, 'category'), findColumn(header, 'amount')], [0, 3, 4]);
  assert.equal(parseNumber(rows[0][4]), -1103.59);
}
// a date column is not taken for a value that shares a word
{
  let [header] = loadTable('Data lettura;Lettura contatore (kWh)\n01/07/2026;15238,3\n');
  assert.deepEqual([findColumn(header, 'date'), findColumn(header, 'lettura', 'kwh')], [0, 1]);
  [header] = loadTable('Order Date,Customer,Total (€)\n2026-08-26 16:44,Elena,188.03\n');
  assert.deepEqual([findColumn(header, 'date'), findColumn(header, 'name', 'cliente', 'customer'),
                    findColumn(header, 'amount', 'totale', 'total')], [0, 1, 2]);
}
// no header and quoted commas; the result also reads as {header, rows}
{
  assert.deepEqual(loadTable('2026-01-01,7.5\n2026-01-02,8\n')[0], []);
  const {header, rows} = loadTable('Nome,Note\nAnna,"caffè, tè"\n');
  assert.deepEqual(header, ['Nome', 'Note']);
  assert.equal(rows[0][1], 'caffè, tè');
}
// carriage-return line endings (Excel for Mac 'CSV (Macintosh)')
{
  const [header, rows] = loadTable('Data;Importo\r01/02/2026;12,00\r02/02/2026;"3,5"\r');
  assert.deepEqual([header, rows], [['Data', 'Importo'], [['01/02/2026', '12,00'], ['02/02/2026', '3,5']]]);
}
// numbers, dates and times
{
  for (const [text, value] of [['1.234,50', 1234.5], ['1,234.50', 1234.5], ['7,5', 7.5], ['-12,30 €', -12.3], ['(12.30)', -12.3]]) {
    assert.equal(parseNumber(text), value, text);
  }
  for (const text of ['2026-10-20 14:03:22', '20/10/2026 14:03', '2026-10-20T14:03:22Z', '20.10.2026']) {
    assert.ok(parseDate(text) instanceof Date, text);
  }
  assert.deepEqual(parseTime('9.05'), {hour: 9, minute: 5, second: 0});
  assert.equal(parseNumber('n/d'), null);
}
// durations as apps export them (2026-10-23: '1:07:05' read as 10705 made every pace ~100 times too large)
{
  const [header, rows] = loadTable('Data;Distanza (km);Durata\n08/01/2026 07:30;10,75;1:07:05\n03/01/2026 07:30;5,32;33:42\n');
  assert.deepEqual([findColumn(header, 'distanza'), findColumn(header, 'duration')], [1, 2]);
  assert.equal(parseDuration(rows[0][2]), 3600 + 7 * 60 + 5);
  assert.equal(parseDuration(rows[1][2]), 33 * 60 + 42);
  for (const [text, value] of [['45', 2700], ['52,5', 3150], ['1h 05m', 3900], ['1h05\'30"', 3930],
                               ['38 min', 2280], ['PT1H2M3S', 3723], ['3725 s', 3725]]) {
    assert.equal(parseDuration(text), value, text);
  }
  assert.equal(parseDuration('veloce'), null);
  assert.equal(findColumn(['Date', 'Distance', 'Moving Time'], 'duration'), 2);
}
// a payer column is a name (2026-10-23: a program matched 'chi ha pagato' literally and crashed)
{
  const [header] = loadTable('Data;Pagato da;Importo (€);Descrizione\n03/10/2026;Anna;45,50;Spesa\n');
  assert.deepEqual([findColumn(header, 'date'), findColumn(header, 'name'), findColumn(header, 'amount'),
                    findColumn(header, 'description')], [0, 1, 2, 3]);
  for (const payer of ['Chi ha pagato', 'Paid by', 'Payer']) {
    assert.equal(findColumn(['Date', payer, 'Amount'], 'name'), 1, payer);
  }
}
// a time or a date is never a number
for (const text of ['33:42', '1:07:05', '03/01/2026', '2026-01-03']) {
  assert.equal(parseNumber(text), null, text);
}
assert.equal(normalise('Temp. Max (°C)'), 'temp max c');
// a missing file is named, never read as data (collaudo-app 2026-11-24: header ['spese.csv'])
for (const name of ['spese.csv', 'dati/spese.tsv', 'export']) {
  assert.throws(() => loadTable(name), /ENOENT|non trovato|not found/i, name);
}
assert.deepEqual(loadTable('a;b\n1;2\n')[0], ['a', 'b']);
console.log('ok');
