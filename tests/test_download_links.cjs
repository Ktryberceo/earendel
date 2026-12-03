// Same filenames in separate turns/branches must retain their artifact identity.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const loader = fs.readFileSync('packaging/loader.js', 'utf8');
const src = loader.slice(loader.indexOf('// Puts Scarica next to a file')).split('})();')[0] + '})();';
const timers = [];
function button(messageId) {
  const host = { nextElementSibling: null, inserted: [], insertAdjacentElement(_, link) {
    this.nextElementSibling = link; this.inserted.push(link);
  }};
  const node={style:{},textContent:'nota.txt 38 B', tagName:'BUTTON', parentElement:host,dataset:{},
    classList:{contains:()=>false}, closest:(selector)=>selector.startsWith('[id^=')?
      {id:'message-'+messageId}:selector==='button[data-earendel-preview-id]'&&node.dataset.earendelPreviewId?node:null};
  return node;
}
const nodes = [button('first'), button('second')];
const boxes = [{id:'message-first'},{id:'message-second'}];
const doneButtons = [];
const messages = Object.fromEntries(['first','second','hidden-branch'].map((key)=>[key,
  {files:[{type:'file',id:key+'-file',name:'nota.txt'}]}]));
let clock = 0;
const elements = new Map();
const listeners = new Map();
const reads = [];
const opened = [];
const inertText = 'Caffè Δοκιμή 日本語 🌍\n<img src=x onerror=alert(1)>\n';
let nextTimeout = 0;
const deadlines = new Map();
const context = {window: {webkit: {messageHandlers: {earendelAttachment: {postMessage: (body) => opened.push(body)}}}}, AbortController, TransformStream, Response, setTimeout(fn) { deadlines.set(++nextTimeout, fn); return nextTimeout; },
  clearTimeout(id) { deadlines.delete(id); }, location:{pathname:'/c/synthetic'}, Date:{now:()=>clock}, Promise,
  fetch:async(url)=>{reads.push(url);return {ok:true,json:async()=>({chat:{history:{messages}}}),
    headers:{get:()=> 'text/plain; charset=utf-8'},text:async()=>inertText};},
  setInterval:(cb)=>{timers.push(cb);return 1;},
  document:{body:{appendChild:(node)=>elements.set(node.id,node)},readyState:'complete',
    addEventListener:(kind,callback)=>listeners.set(kind,callback),getElementById:(id)=>elements.get(id),
    querySelectorAll:(selector)=>selector==='[id^="message-"]'?boxes:selector==='.buttons button'?doneButtons:nodes,
    createElement:()=>({dataset:{},style:{},setAttribute(){},addEventListener(){},
      remove(){ if(this.id) elements.delete(this.id); },
      appendChild(node){(this.children=this.children||[]).push(node);if(node.id)elements.set(node.id,node);},
      classList:{contains:(x)=>x==='earendel-scarica'}})}};
vm.runInNewContext(src, context);
(async()=>{
  await new Promise(setImmediate);
  for (let i=0;i<3;i++) {timers[0]();await new Promise(setImmediate);}
  nodes.forEach((node,i)=>{
    const id=i?'second-file':'first-file';
    assert.equal(node.parentElement.inserted.length,1);
    assert.equal(node.parentElement.inserted[0].dataset.fileId,id);
    assert.equal(node.parentElement.inserted[0].href,'/api/v1/files/'+id+'/content?attachment=true');
    assert.match(node.parentElement.inserted[0].style.cssText,/align-self:flex-start;width:max-content/);
    assert.equal(node.dataset.earendelPreviewId,id);
  });
  let prevented=false,stopped=false;
  listeners.get('click')({target:nodes[1],preventDefault(){prevented=true;},stopPropagation(){stopped=true;}});
  await new Promise(setImmediate);
  assert.ok(prevented&&stopped);
  assert.equal(opened.length, 1, "opening a chip gives the native panel its close signal");
  assert.equal(typeof context.window.__earendelCloseAttachment, "function", "the native panel can dismiss the chip");
  assert.ok(reads.includes('/api/v1/files/second-file/content'));
  assert.equal(elements.get('earendel-file-body').textContent,inertText);
  assert.equal(elements.get('earendel-file-name').textContent,'nota.txt');
  // Same-name previews may complete out of order. Late A must not replace B.
  const pending = new Map();
  context.fetch=(url)=>new Promise((resolve)=>pending.set(url,resolve));
  const click=(node)=>listeners.get('click')({target:node,preventDefault(){},stopPropagation(){}});
  const response=(text,ok=true)=>({ok,headers:{get:()=> 'text/plain'},text:async()=>text});
  click(nodes[0]);click(nodes[1]);
  pending.get('/api/v1/files/second-file/content')(response('CURRENT SECOND'));
  await new Promise(setImmediate);
  pending.get('/api/v1/files/first-file/content')(response('STALE FIRST'));
  await new Promise(setImmediate);
  assert.equal(elements.get('earendel-file-body').textContent,'CURRENT SECOND');
  click(nodes[0]);click(nodes[1]);
  pending.get('/api/v1/files/second-file/content')(response('SECOND AFTER OLD ERROR'));
  await new Promise(setImmediate);
  pending.get('/api/v1/files/first-file/content')(response('',false));
  await new Promise(setImmediate);
  assert.equal(elements.get('earendel-file-body').textContent,'SECOND AFTER OLD ERROR');
  // A binary file (a PDF, an archive) is not dumped as text: a short sentence and its download.
  const body=elements.get('earendel-file-body');
  body.children=[];
  click(nodes[1]);
  pending.get('/api/v1/files/second-file/content')({ok:true,headers:{get:()=> 'application/pdf'},text:async()=>'%PDF-1.7\n\uFFFD\uFFFD\u0000stream'});
  await new Promise(setImmediate);await new Promise(setImmediate);
  assert.doesNotMatch(body.textContent,/PDF-1\.7/,'the bytes are not shown as text');
  assert.match(body.textContent,/non si può mostrare qui/);
  const download=body.children.at(-1);
  assert.equal(download.href,'/api/v1/files/second-file/content?attachment=true');
  assert.equal(download.textContent,'Scarica nota.txt');
  // A PDF whose first bytes look like text is still not shown as text.
  click(nodes[1]);
  pending.get('/api/v1/files/second-file/content')({ok:true,headers:{get:()=> 'application/pdf'},text:async()=>'%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj'});
  await new Promise(setImmediate);await new Promise(setImmediate);
  assert.match(body.textContent,/non si può mostrare qui/);
  // A text file stays text even with an undecodable byte (a Latin-1 CSV with accented letters).
  click(nodes[1]);
  pending.get('/api/v1/files/second-file/content')({ok:true,headers:{get:()=> 'text/csv'},text:async()=>'citt\uFFFD;totale\nRoma;12'});
  await new Promise(setImmediate);await new Promise(setImmediate);
  assert.equal(body.textContent,'citt\uFFFD;totale\nRoma;12');
  // A source file served without a text type stays text too.
  click(nodes[1]);
  pending.get('/api/v1/files/second-file/content')({ok:true,headers:{get:()=> 'application/octet-stream'},text:async()=>'fn main() {}\n'});
  await new Promise(setImmediate);await new Promise(setImmediate);
  assert.equal(body.textContent,'fn main() {}\n');
  // A failure says which answer came back.
  click(nodes[1]);
  pending.get('/api/v1/files/second-file/content')({ok:false,status:404,headers:{get:()=> ''},text:async()=>''});
  await new Promise(setImmediate);await new Promise(setImmediate);
  assert.equal(body.textContent,'Non sono riuscito ad aprire il file (HTTP 404).');
  // The service sends headers and one body chunk, then stops writing without closing.
  let feed;
  const pendingBody = new ReadableStream({start(controller) { feed = controller; }});
  context.fetch = async (url, options) => {
    options?.signal?.addEventListener('abort', () => feed.error(new Error('disconnected')));
    return new Response(pendingBody);
  };
  click(nodes[1]);
  const beforeChunk = nextTimeout;
  feed.enqueue(new TextEncoder().encode('first bytes'));
  await new Promise(setImmediate);
  assert.match(body.textContent, /Caricamento/);
  assert.ok(nextTimeout > beforeChunk, 'each chunk renews the wait');
  for (const tick of [...deadlines.values()]) tick();
  await new Promise(setImmediate);
  assert.equal(body.textContent,'Non sono riuscito ad aprire il file.');
  let chatReads=0;
  context.fetch=async()=>{chatReads++;return {ok:true,json:async()=>({chat:{history:{messages}}})};};
  // A new verified attachment appears after an earlier empty cached fetch: it is attached on the
  // next refresh once the page shows the new message, not after 30 s.
  nodes[0].parentElement.nextElementSibling=null;
  nodes[0].parentElement.inserted=[];
  delete messages.first;
  boxes.push({id:'message-third'});
  clock=5000;timers[0]();await new Promise(setImmediate);
  assert.equal(nodes[0].parentElement.inserted.length,0);
  messages.first={files:[{type:'file',id:'new-first-file',name:'nota.txt'}]};
  boxes.push({id:'message-fourth'});
  clock=10000;timers[0]();await new Promise(setImmediate);
  assert.equal(nodes[0].parentElement.inserted.length,1);
  assert.equal(nodes[0].parentElement.inserted[0].dataset.fileId,'new-first-file');
  // Nothing new on the page: the whole chat is not read again every 5 s (audit 2026-11-29)...
  const before=chatReads;
  for (const t of [15000,20000,25000,30000]) {clock=t;timers[0]();await new Promise(setImmediate);}
  assert.equal(chatReads,before,'no read while the page is unchanged');
  // ...but at most a minute later, in case the host added a file without a page change.
  clock=71000;timers[0]();await new Promise(setImmediate);
  assert.equal(chatReads,before+1);
  // A job that showed only status lines delivers its files with no new message and no streaming
  // cursor: the done message's buttons (ResponseMessage.svelte) are what changes, and the chat is read.
  const beforeDone=chatReads;
  doneButtons.push({}, {});
  clock=72000;timers[0]();await new Promise(setImmediate);
  assert.equal(chatReads,beforeDone+1,'read when the answer is done');
  // A failed read keeps the files already placed instead of forgetting them.
  context.fetch=async()=>({ok:false,status:503});
  boxes.push({id:'message-fifth'});
  nodes[0].parentElement.nextElementSibling=null;
  nodes[0].parentElement.inserted=[];
  clock=76000;timers[0]();await new Promise(setImmediate);await new Promise(setImmediate);
  assert.equal(nodes[0].parentElement.inserted.length,1,'placed again from the list it had');
  for (const key of ['first', 'second', 'hidden-branch']) {
    messages[key] = {role: 'assistant', files: [{type:'file', id:'current-id', name:'nota.txt'}]};
  }
  context.fetch = async () => ({ok:true, json:async()=>({chat:{history:{messages}}})});
  boxes.push({id:'message-sixth'});
  clock=80000;timers[0]();await new Promise(setImmediate);
  assert.equal(nodes[0].style.display,'none','an earlier chip for the same stored file disappears');
  assert.equal(nodes[0].parentElement.nextElementSibling.style.display,'none');
  assert.notEqual(nodes[1].style.display,'none','an invisible branch must not hide the latest chip here');
  assert.equal(nodes[1].dataset.earendelPreviewId,'current-id');
  nodes.pop();
  boxes.pop();
  clock=85000;timers[0]();await new Promise(setImmediate);
  assert.notEqual(nodes[0].style.display,'none','the earlier branch can still open the file');
  context.window.__earendelCloseAttachment();
  assert.ok(!elements.has('earendel-file'), "reopening the native panel removes the attachment");
  assert.equal(opened.length, 1, "switching files within the same preview keeps the panel closed");
  // The host can hand over the same file while the saved chat still contains just the
  // earlier answer. Svelte renders both chips again, without a change of message count.
  const realFile = {id:'same-stored-file', name:'letture.html', type:'file', size:6345};
  const originalCount = chatReads;
  const old = button('first'), recent = button('repeated');
  for (const [chip, id] of [[old, 'first'], [recent, 'repeated']]) {
    const closest = chip.closest;
    const message = {id:'message-'+id, querySelector: key => key === '#response-content-container' ? {} : null};
    chip.closest = key => key.startsWith('[id^=') ? message : closest(key);
    chip.textContent = 'letture.html 6.2 KB';
    chip.__earendelFile = realFile;
  }
  nodes.splice(0, nodes.length, old, recent);
  context.window.__earendelFileRendered?.();
  await new Promise(setImmediate);
  assert.equal(recent.parentElement.nextElementSibling?.href, '/api/v1/files/same-stored-file/content?attachment=true',
    'the new response has its download without waiting for a chat refresh');
  assert.equal(old.style.display,'none');
  assert.notEqual(recent.style.display,'none');
  assert.equal(chatReads,originalCount);
  let controlled = false;
  context.fetch = async () => response('<title>Letture Segnate</title>');
  listeners.get('click')({target:recent,preventDefault(){controlled=true;},stopPropagation(){}});
  await new Promise(setImmediate);
  assert.equal(controlled,true, 'the WebUI file dialog never receives this chip click');
  assert.equal(opened.length,2, 'opening the new HTML tells the native panel to close');
  assert.equal(elements.get('earendel-file-body').textContent,'<title>Letture Segnate</title>');
  const documents = [];
  context.window.webkit.messageHandlers.earendelAttachmentDocument = {postMessage: (body) => documents.push(body)};
  click(recent);
  await new Promise(setImmediate);
  assert.equal(documents[0].html, true);
  assert.equal(documents[0].text, '<title>Letture Segnate</title>');
  assert.ok(!elements.has('earendel-file'), 'native IDE takes the place of the plain-text pane');
  context.fetch = async () => response(inertText);
  click(nodes[0]);
  await new Promise(setImmediate);
  assert.equal(documents.at(-1).text, inertText, 'source is passed verbatim as data');
  assert.equal(documents.at(-1).path, '', 'the loader does not infer a project path');
  // Svelte replaces the button while its old sibling link survives the branch switch.
  nodes.splice(0, nodes.length, old);
  old.style = {};
  delete old.dataset.earendelRevised;
  context.window.__earendelFileRendered();
  await new Promise(setImmediate);
  assert.notEqual(old.parentElement.nextElementSibling.style.display, 'none', 'the surviving link is visible again');
  console.log('PASS: same-name turns, hidden branch exclusion, repeated refresh');
})();
