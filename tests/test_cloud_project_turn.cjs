// Exercise the shipped fetch wrapper and composer with an in-memory host. No provider or browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Cloud project consent before sending.');
const code = start < 0 ? '' : source.slice(start, source.indexOf('\n})();', start) + 6);
const flush = () => new Promise(resolve => setImmediate(resolve));

function page() {
  const calls = [];
  const nodes = {};
  const timers = [];
  const events = {};
  function node() {
    return {style: {}, textContent: '', children: [], events: {}, hidden: false,
      appendChild(n) { this.children.push(n); n.parentNode = n.parentElement = this; return n; },
      insertBefore(n) { this.children.unshift(n); n.parentNode = n.parentElement = this; },
      setAttribute() {}, addEventListener(name, fn) { this.events[name] = fn; },
      focus() {}, click() { this.events.click({isTrusted:true, preventDefault() {}, stopPropagation() {}}); }};
  }
  const input = nodes['chat-input'] = node();
  input.innerText = 'Costruisci un progetto';
  const composer = nodes['message-input-container'] = node();
  const response = (b, status=200) => Response.json(b, {status});
  const host = {mode:'new', path:'', model:'cloud/chatgpt/gpt-test', provider:'ChatGPT'};
  let fail = false;
  let resolver = () => host;
  const env = {
    URL, Headers, Request, Response, AbortController, setTimeout, clearTimeout,
    location:{href:'http://localhost/c/chat1', origin:'http://localhost', pathname:'/c/chat1'},
    setInterval(fn) { timers.push(fn); }, sessionStorage:{getItem: () => '["local-default"]'},
    localStorage:{ getItem(key) { return key === 'token' ? 'login' : ''; } },
    document:{readyState:'complete', createElement:node, getElementById:id=>nodes[id], addEventListener(name, fn) { events[name]=fn; }},
    __earendelProjectMode: () => true,
    async fetch(input, init) {
      const url = new URL(input instanceof Request ? input.url : input, env.location.href);
      const req = new Request(input instanceof Request ? input : url, init);
      const body = await req.json();
      calls.push({path:url.pathname, body, headers:req.headers});
      if (url.pathname.endsWith('/project-turn')) {
        if (fail) return response({detail:'Provider non disponibile'}, 409);
        const resolved = resolver(body);
        if (body.action === 'authorize') return response({...resolved, token:'test-grant'});
        return response({...resolved});
      }
      return response({ok:true});
    }
  };
  env.window = env;
  vm.runInNewContext(code, env);
  function all(e) { return [e, ...e.children.flatMap(all)]; }
  function visible(n) { return !n.hidden && (!n.parentElement || visible(n.parentElement)); }
  const shown = () => all(composer).filter(visible).map(n=>n.textContent).join(' ');
  const action = text => all(composer).find(n => !n.hidden && n.textContent === text);
  async function ready() { await env.__earendelCloudProjectRefresh?.(); await flush(); }
  function send(id='a1', opts={}, gesture=true, headers={}) {
    if (gesture === 'enter') events.keydown?.({type:'keydown',key:'Enter',isTrusted:true,target:{closest:q=>q==='#chat-input'}});
    else if (gesture) events.click?.({type:'click', isTrusted:true, target:{closest:q=>q==='#send-message-button'}});
    return env.fetch('http://localhost/api/chat/completions', {method:'POST',
      headers:{authorization:'Bearer login','content-type':'application/json',...headers}, body:JSON.stringify({
        chat_id:'chat1', id, model:'local-default', user_message:{role:'user', content:input.innerText}, ...opts})});
  }
  return {env, calls, host, approveDraft() {
    const checkbox=all(composer).find(n=>n.type==='checkbox' && visible(n));
    assert.ok(checkbox); checkbox.checked=true; checkbox.events.change({isTrusted:true});
  }, ready, send, shown, action, input, resolveWith:fn=>{resolver=fn;},
    fail:()=>{fail=true;}, forwarded:()=>calls.filter(c=>c.path.endsWith('/completions'))};
}

const timeout = setTimeout(() => { throw new Error('an unanswered confirmation left the test pending'); }, 5000);
(async () => {
  {
    const p = page(); p.host.mode = 'handover'; await p.ready();
    assert.equal(p.shown().trim(), '');
    assert.ok((await p.send()).ok);
    assert.ok(!p.calls.some(c => c.body.action === 'authorize'));
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Local-Handover'), '1');
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Project-Grant'), null);
  }
  {
    const p = page(); await p.ready();
    assert.match(p.shown(), /ChatGPT/);
    assert.match(p.shown(), /file/);
    assert.ok((await p.send()).ok);
    const auth = p.calls.find(c=>c.body.action==='authorize');
    assert.equal(auth.body.expected_model, 'cloud/chatgpt/gpt-test');
    assert.equal(auth.body.model, 'local-default', 'resolve the native selection again at authorization');
    assert.equal(auth.body.message_id,'a1');
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Project-Grant'), 'test-grant');
    assert.ok(!JSON.stringify(p.forwarded()[0].body).includes('test-grant'));
  }
  {
    const p = page(); p.host.mode='existing'; p.host.path='/progetti/scena'; await p.ready();
    assert.match(p.shown(), /\/progetti\/scena/);
    const result = p.send(); await flush(); await flush();
    assert.equal(p.forwarded().length,0);
    assert.ok(!p.calls.some(c=>c.body.action==='authorize'));
    p.action('Annulla').click(); assert.equal((await result).ok,false);
    assert.equal(p.forwarded().length,0);
    assert.match(p.shown(),/Invio cloud annullato/);
    const approved = p.send('a2'); await flush(); await flush();
    p.action('Conferma e invia').click(); assert.ok((await approved).ok);
    assert.equal(p.calls.find(c=>c.body.action==='authorize').body.confirmed,true);
    assert.equal(p.forwarded().length,1);
  }
  {
    const p = page(); await p.ready(); p.host.model='cloud/other/changed'; p.host.provider='Other';
    const result=p.send(); await flush(); await flush();
    assert.equal(p.forwarded().length,0,'a changed model cannot use the previous send notice');
    assert.match(p.shown(), /Other/); p.action('Annulla').click(); await result;
  }
  {
    const p=page(); p.host.mode='chat'; await p.ready();
    assert.ok((await p.send()).ok); assert.equal(p.forwarded().length,1);
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Project-Grant'), null);
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Expected-Cloud-Model'),p.host.model);
    assert.ok(!p.calls.some(c=>c.body.action==='authorize'));
  }
  {
    const p=page(); await p.ready(); p.fail();
    const res=await p.send(); assert.equal(res.ok,false);
    assert.match((await res.json()).detail,/Provider non disponibile/); assert.match(p.shown(),/Provider non disponibile/); assert.equal(p.forwarded().length,0);
  }
  {
    const p=page(); p.host.mode='existing'; p.host.path='/progetti/manuale'; await p.ready();
    const res=p.send(); await flush(); await flush();
    p.input.innerText='Messaggio diverso';
    p.action('Conferma e invia').click();
    assert.equal((await res).ok,false,'changing the draft invalidates the displayed confirmation');
    assert.equal(p.forwarded().length,0);
  }
  {
    const p=page(); p.host.mode='persistent'; p.host.path='/progetti/teatro'; await p.ready();
    assert.ok((await p.send()).ok);
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Expected-Cloud-Model'), p.host.model);
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Project-Grant'),'test-grant');
  }
  {
    // Replayed context of 011bd52b: one chat already has a project with permanent permission.
    const p = page(); p.env.__earendelProjectMode = () => false;
    p.resolveWith(q => q.text === 'crea un nuovo gioco'
      ? {...p.host, mode:'new', path:q.message_id ? '/progetti/gioco-nuovo' : ''}
      : {...p.host, mode:'persistent', path:'/progetti/vecchio'});
    await p.ready(); assert.match(p.shown(), /vecchio/);
    p.input.innerText='crea un nuovo gioco'; await p.ready();
    assert.match(p.shown(), /solo per questo lavoro/);
    const res=await p.send('assistant-game');
    assert.ok(res.ok); assert.equal(p.forwarded().length,1);
    const auth=p.calls.find(c=>c.body.action==='authorize');
    assert.equal(auth.body.confirmed,false,'the informed Send authorizes one new game');
    assert.equal(auth.body.path,'/progetti/gioco-nuovo');
    assert.equal(auth.body.project_mode,false);
  }
  {
    const p=page(); await p.ready();
    const res=p.send('script',{},false); await flush(); await flush();
    assert.equal(p.forwarded().length,0,'a synthetic send cannot take the one-click grant');
    p.action('Annulla').click(); assert.equal((await res).ok,false);
  }
  {
    const p=page(); p.resolveWith(()=>({mode:'local'})); await p.ready();
    assert.equal(p.shown().trim(),'');
    const res=await p.send('local',{},true,{'X-Earendel-Project-Grant':'old','X-Earendel-Expected-Cloud-Model':'cloud/old/x'});
    assert.ok(res.ok); assert.equal(p.forwarded()[0].headers.get('X-Earendel-Project-Grant'),null);
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Expected-Cloud-Model'),null);
  }
  {
    const p=page(); p.host.mode='existing'; p.host.path='/progetti/casa'; await p.ready();
    p.approveDraft(); assert.ok((await p.send()).ok);
    assert.equal(p.calls.find(c=>c.body.action==='authorize').body.confirmed,true);
    const later=p.send('a2'); await flush(); await flush();
    assert.equal(p.forwarded().length,1,'draft confirmation is consumed only once');
    p.action('Annulla').click(); await later;
  }
  {
    const p=page(); p.host.mode='chat'; await p.ready();
    p.resolveWith(()=>({mode:'local'}));
    const res=await p.send(); assert.equal(res.ok,false);
    assert.match((await res.json()).detail,/modello cloud è cambiata/);
    assert.equal(p.forwarded().length,0,'losing the native cloud choice must not dispatch locally');
  }
  {
    const p=page(); p.env.location.pathname='/';
    p.env.__earendelCloudSelected?.('cloud/chatgpt/gpt-test','');
    p.input.innerText='crea un nuovo gioco';
    const result=p.send('fresh', {parent_id:null}, 'enter');
    await flush(); await flush();
    assert.equal(p.forwarded().length,1,'informed native selection and immediate send need only one gesture for an empty project');
    assert.ok((await result).ok);
    assert.ok(p.calls.every(c=>c.path.endsWith('/project-turn') || c.path.endsWith('/completions')));
  }
  {
    const p=page(); p.env.location.pathname='/';
    p.env.__earendelCloudSelected('cloud/chatgpt/gpt-test','');
    p.input.innerText='crea un nuovo progetto';
    let tries=0;
    p.resolveWith(q => q.message_id && tries++ === 0 ? {mode:'local'} : p.host);
    assert.ok((await p.send('first', {parent_id:null}, 'enter')).ok);
    assert.ok(tries >= 2);
    assert.equal(p.forwarded()[0].headers.get('X-Earendel-Expected-Cloud-Model'),p.host.model);
  }
  {
    const p=page(); await p.ready(); p.input.innerText += ' più grande';
    const pending=p.env.__earendelCloudProjectRefresh();
    assert.match(p.shown(), /file che produrrà/, 'the disclosure stays visible while rechecking edits');
    await pending;
    assert.ok(p.calls.every(c=>c.path==='/earendel/cloud/project-turn'),'typing uses only the local preview');
  }
  {
    const p=page(); p.env.location.pathname='/';
    p.env.__earendelWebCloudSelected('cloud/chatgpt/gpt-test');
    p.input.innerText='crea un nuovo progetto';
    assert.ok((await p.send('web', {parent_id:null,model:'cloud/chatgpt/gpt-test'}, 'enter')).ok);
    p.input.innerText='crea un altro gioco';
    const later=p.send('web2', {parent_id:null,model:'cloud/chatgpt/gpt-test'}, 'enter');
    await flush(); await flush();
    assert.equal(p.forwarded().length,1,'an earlier menu choice cannot grant two unseen project drafts');
    p.action('Annulla').click(); await later;
  }
  {
    const p=page(); p.host.mode='chat'; await p.ready();
    for (const [extra, expected] of [
      [{attachments:{document:'source'}},true], [{metadata:{file_ids:'source'}},true],
      [{user_message:{role:'user',content:[{type:'input_text',text:'Ciao'}]}},false],
      [{messages:[{role:'user',content:[{type:'image_url'}]}]},true]
    ]) {
      assert.ok((await p.send('inputs',extra)).ok);
      assert.equal(p.calls.filter(c=>c.body.message_id==='inputs').at(-1).body.has_files,expected);
    }
  }
  console.log('ok');
})().catch(err=>{ console.error(err); process.exitCode=1; }).finally(()=>clearTimeout(timeout));
