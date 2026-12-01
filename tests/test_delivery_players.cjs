const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const loader = fs.readFileSync('packaging/loader.js', 'utf8');
const source = loader.slice(loader.indexOf('// Puts Scarica next to a file')).split('})();')[0] + '})();';
const video = {type: 'file', id: '00000000-0000-4000-8000-000000000028', name: 'circle_animation.mp4',
  size: 91558, content_type: 'video/mp4'}; // accept-261201-…-28-en, before players
const audio = {type: 'file', id: 'sound', name: 'Low tone.m4a', size: 8391, content_type: 'audio/mp4'};

function page(messages) {
  const elements = new Map(), listeners = new Map(), buttons = [], boxes = [], reads = [];
  let tick;
  function element(tag) {
    return {tagName: tag.toUpperCase(), dataset: {}, style: {}, children: [], textContent: '',
      setAttribute(key, value) { this[key] = value; }, addEventListener() {},
      classList: {contains: (name) => name === 'earendel-scarica' && tag === 'a'},
      appendChild(child) { this.children.push(child); child.parentElement = this; if (child.id) elements.set(child.id, child); },
      remove() { const children = this.parentElement.children; children.splice(children.indexOf(this), 1); },
      before(child) { child.parentElement = this.parentElement; this.parentElement.children.splice(this.parentElement.children.indexOf(this), 0, child); },
      insertAdjacentElement(_, child) { this.nextElementSibling = child; this.appendChild(child); }};
  }
  for (const [id, message] of Object.entries(messages)) {
    const box = element('div'), content = element('div');
    box.id = 'message-' + id;
    box.querySelector = (selector) => selector === '#response-content-container' ? content : null;
    elements.set(box.id, box);
    boxes.push(box);
    box.appendChild(content);
    for (const file of message.files.filter(f => f.type === 'file')) {
      const holder = element('div'), button = element('button');
      button.textContent = file.name + ' 89.4 KB';
      button.closest = (selector) => selector.startsWith('[id^=') ? box :
        selector === 'button[data-earendel-preview-id]' && button.dataset.earendelPreviewId ? button : null;
      holder.appendChild(button);
      buttons.push(button);
    }
  }
  const context = {location: {pathname: '/c/media'}, document: {body: element('body'), readyState: 'complete',
    addEventListener: (event, fn) => listeners.set(event, fn), createElement: element,
    getElementById: (id) => elements.get(id), querySelectorAll: (s) =>
      s === '[id^="message-"]' ? boxes : s === "button, a[href='#']" ? buttons : []},
    fetch: async (url) => { reads.push(url); assert.equal(url, '/api/v1/chats/media'); return {
      ok: true, json: async () => ({chat: {history: {messages}}})}; },
    setInterval(fn) { tick = fn; }, AbortController, setTimeout, clearTimeout};
  vm.runInNewContext(source, context);
  return {boxes, buttons, elements, reads, refresh: () => tick(),
    click: button => listeners.get('click')({target: button, preventDefault() {}, stopPropagation() {}})};
}

test('the saved MP4 and a newly delivered sound play in their answer and chip pane', async () => {
  const p = page({before: {role: 'assistant', files: [video]},
    after: {role: 'assistant', files: [{...audio, type: 'audio', url: '/api/v1/files/sound/content'}, audio]},
    user: {role: 'user', files: [video]}});
  await new Promise(setImmediate);
  const inline = (box) => box.children.filter(n => n.tagName === 'VIDEO' || n.tagName === 'AUDIO');
  for (const [i, file] of [video, audio].entries()) {
    const [player] = inline(p.boxes[i]);
    assert.ok(player, 'a visible answer player for ' + file.name);
    const kind = file.content_type.split('/')[0];
    assert.equal(player.tagName, kind.toUpperCase());
    assert.equal(player.controls, true);
    assert.ok(!player.autoplay);
    assert.equal(player.src.split('#')[0], '/api/v1/files/' + file.id + '/content');
    if (kind === 'video') {
      assert.equal(player.playsInline, true);
      assert.equal(player.preload, 'metadata');
      assert.ok(player.src.endsWith('#t=0.001'), 'WebKit is asked for the opening frame');
      assert.equal(player.style.width, '100%');
      assert.equal(player.style.height, 'auto');
    }
    p.refresh();
    await new Promise(setImmediate);
    assert.deepEqual(inline(p.boxes[i]), [player], 'refresh preserves playback');
    p.click(p.buttons[i]);
    const pane = p.elements.get('earendel-file-body');
    const opened = pane.children.at(-1);
    assert.equal(opened.tagName, player.tagName);
    assert.equal(opened.src, player.src);
    assert.equal(opened.controls, true);
  }
  assert.deepEqual(inline(p.boxes[2]), [], 'user uploads keep their original presentation');
  assert.deepEqual(p.reads, ['/api/v1/chats/media'], 'only the player requests the media bytes');
});

test('video and sound formats select the native control, while a binary download has no player', async () => {
  const cases = [['mp4', 'video/mp4'], ['mov', 'video/quicktime'], ['webm', 'video/webm'],
    ['wav', 'audio/wav'], ['mp3', 'audio/mpeg'], ['m4a', 'audio/mp4'], ['ogg', 'audio/ogg'], ['flac', 'audio/flac'],
    ['zip', 'application/zip']];
  const messages = Object.fromEntries(cases.map(([extension, mime]) => [extension, {role: 'assistant',
    files: [{type: 'file', id: extension, name: 'result.' + extension, content_type: mime}]}]));
  const p = page(messages);
  await new Promise(setImmediate);
  cases.forEach(([extension, mime], i) => {
    const children = p.boxes[i].children;
    if (extension === 'zip') {
      assert.deepEqual(children.map(n => n.tagName), ['DIV']);
      return;
    }
    const tag = mime.split('/')[0].toUpperCase();
    assert.deepEqual(children.map(n => n.tagName), [tag, 'DIV']);
    p.click(p.buttons[i]);
    assert.equal(p.elements.get('earendel-file-body').children.at(-1).tagName, tag);
  });
});
