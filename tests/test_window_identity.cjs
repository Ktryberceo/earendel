const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

const swift = fs.readFileSync(path.join(__dirname, '../packaging/EarendelWindow.swift'), 'utf8');
const functionBody = swift.slice(swift.indexOf('private func startupScript('));
const source = functionBody.split('let source = """')[1].split('    """')[0]
  .replaceAll('\\(windowSessionID)', '11111111-2222-3333-4444-555555555555')
  .replaceAll('\\(tokenLine)', '')
  .replaceAll('\\(preferredLocale())', 'it-IT')
  .replaceAll('\\(L10n.loaderTableJSON())', '{}')
  // A Swift string literal writes a backslash as \\: the page receives one.
  .replaceAll('\\\\', '\\');
function fixture(origin = 'http://127.0.0.1:47321', replies = []) {
  const requests = [];
  const location = new URL(origin + '/c/owned');
  class BrowserRequest extends Request {
    constructor(input, init) { super(input instanceof Request ? input : new URL(input, location.href), init); }
  }
  const window = { fetch: async (input, init) => { requests.push(new BrowserRequest(input, init)); return {ok:true}; } };
  vm.runInNewContext(source, {window, location, URL, Request: BrowserRequest, Headers,
    document: {
      addEventListener() {},
      querySelectorAll(selector) {
        assert.equal(selector, '#messages-container .chat-user, #messages-container .chat-assistant');
        return replies.map(id => ({
          closest(selector) {
            assert.equal(selector, '[id^="message-"]');
            return {id: 'message-' + id};
          }
        }));
      }
    }, Date, localStorage: {getItem: () => 'it-IT', setItem() {}},
    // The Stop button's poll (every 2 s) is not what these tests check: timers never fire here.
    setInterval() { return 0; }, setTimeout() { return 0; },
    // The Stop button also watches the page for changes; the page never changes here.
    MutationObserver: class { observe() {} }});
  return {window, requests, Request: BrowserRequest};
}

test('both native Stop shapes carry the completion owner without losing auth/body', async () => {
  const {window, requests} = fixture(undefined, ['previous', 'visible']);
  for (const endpoint of ['/api/chat/completions', '/api/tasks/stop/earendel-project-owned', '/api/tasks/chat/chat-owned/stop']) {
    await window.fetch(endpoint, {method: 'POST', headers: {Authorization: 'Bearer fixture'}, body: '{"owned":true}'});
    const request = requests.at(-1);
    assert.equal(request.headers.get('X-Earendel-Window'), '11111111-2222-3333-4444-555555555555');
    assert.equal(request.headers.get('Authorization'), 'Bearer fixture');
    assert.equal(request.headers.get('X-Earendel-Stop-Response'), endpoint.includes('/tasks/chat/') ? 'visible' : null);
    assert.equal(request.method, 'POST');
    assert.equal(await request.text(), '{"owned":true}');
  }
});

test('Request input and method override retain the exact window binding', async () => {
  const {window, requests, Request} = fixture();
  await window.fetch(new Request('http://127.0.0.1:47321/api/tasks/chat/c/stop', {method:'POST', body:'{}'}));
  assert.ok(requests.at(-1).headers.has('X-Earendel-Window'));
  assert.equal(requests.at(-1).headers.get('X-Earendel-Stop-Response'), 'unresolved');
  await window.fetch('/api/tasks/chat/c/stop', {method:'POST', headers:{'X-Earendel-Stop-Response':'*'}});
  assert.equal(requests.at(-1).headers.get('X-Earendel-Stop-Response'), '*');
  await window.fetch(new Request('http://127.0.0.1:47321/api/tasks/stop/t'), {method:'POST', body:'{}'});
  assert.ok(requests.at(-1).headers.has('X-Earendel-Window'));
});

test('window identity never leaks to external origins or unrelated/read-only requests', async () => {
  const {window, requests} = fixture();
  for (const [url, method] of [
    ['https://external.invalid/api/tasks/stop/t', 'POST'],
    ['http://127.0.0.1:47322/api/tasks/stop/t', 'POST'],
    ['/api/tasks/stop/t', 'GET'], ['/api/tasks/chat/c', 'POST'], ['/api/v1/files/f/content', 'GET']
  ]) {
    await window.fetch(url, {method});
    assert.equal(requests.at(-1).headers.has('X-Earendel-Window'), false);
  }
  const other = fixture('http://external.invalid:47321');
  await other.window.fetch('/api/tasks/stop/t', {method:'POST'});
  assert.equal(other.requests.at(-1).headers.has('X-Earendel-Window'), false);
});
