"""EAR-101 contract oracles and fault boundaries; no provider or personal storage."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import file_contract as fc
import reasoning
import context_budget as budget
import write_file_tool as writer
import task_loop as loop
import runtime_diagnostics as diagnostics

FIXTURES = json.loads((ROOT / 'tests/behavior-fixtures/text-export-v1.json').read_text())['cases']
PINS_SPEC = importlib.util.spec_from_file_location('test_skill_pins', ROOT / 'scripts/pin-chat-models.py')
pins = importlib.util.module_from_spec(PINS_SPEC)
PINS_SPEC.loader.exec_module(pins)


def request(content='Testo.', name='nota.txt'):
    return f'Crea un file TXT chiamato {name} con questo testo esatto:\n```text\n{content}\n```'


def body(prompt=None):
    return {'id': 'reply', 'chat_id': 'chat', 'model': pins.CHAT_MODELS[0],
            'messages': [{'role': 'user', 'content': prompt or request()}]}


def proof(content='Testo.', name='nota.txt', ident='one'):
    payload = content.encode()
    card = {'type': 'file', 'id': ident, 'name': name, 'size': len(payload), 'content_type': 'text/plain'}
    receipt = {'ok': True, 'operation': 'write_file', 'file': card, 'sha256': hashlib.sha256(payload).hexdigest(),
               'skill_id': fc.SKILL_ID, 'skill_version': fc.SKILL_VERSION}
    return {'done': True, 'files': [], 'output': [
        {'type': 'function_call', 'call_id': 'c', 'name': 'write_file', 'status': 'completed'},
        {'type': 'function_call_output', 'call_id': 'c', 'status': 'completed', 'output': json.dumps(receipt)}]}, payload, card


class Selection(unittest.TestCase):
    def test_frozen_positive_bytes_and_identity(self):
        for case in FIXTURES:
            with self.subTest(case=case['id']):
                contract = fc.requested_file(body(case['prompt']))
                self.assertEqual(contract['content'].encode(), case['expected'].encode())
                self.assertEqual((contract['skill_id'], contract['skill_version']), (fc.SKILL_ID, '1.0.0'))
                self.assertEqual(contract['name'], 'nota.txt' if case['id'] in ('F01','F02','F05') else
                                 {'F03':'spazi.txt','F04':'formats.txt','F06':'literal.txt','F07':'limite.txt'}[case['id']])

    def test_invalid_payload_boundaries(self):
        for payload in ('', ' \t\n', 'A'*4097, 'è'*2049, 'a\rb', 'a\0b', '\ufeffabc', 'a\x1fb'):
            with self.subTest(payload_length=len(payload)):
                self.assertEqual(fc.text_export(body(request(payload)))['skill_error'], 'input_invalid')

    def test_framing_names_and_second_actions_rejected(self):
        bad = [request(name=n) for n in ('/tmp/a.txt','../a.txt','a.pdf','a b.txt','a'*65+'.txt')]
        bad += [request().replace('```text\n',''), request()[:-3], request()+'\n'+request(),
                request()+'\nInvia una email.', 'Crea un file TXT con questo testo esatto:\nTesto.']
        for prompt in bad:
            with self.subTest(prompt=prompt[:70]):
                self.assertEqual(fc.text_export(body(prompt))['skill_error'], 'input_invalid')

    def test_no_activation_or_legacy_regression(self):
        for prompt in ('Non '+request(), 'Come '+request(), 'Spiega '+request(), '"'+request()+'"',
                       '```text\nCrea un file TXT con questo testo esatto:\n```', 'Crea una nota TXT sul giardinaggio',
                       'Sì, crealo.', 'Crea un PDF con questo testo esatto:\n```text\nA\n```'):
            self.assertIsNone(fc.text_export(body(prompt)))
        for filename in ('development-v2.json', 'reserved-v2.json'):
            corpus=json.loads((ROOT/'tests/behavior-fixtures'/filename).read_text())
            for case in corpus['cases']:
                self.assertIsNone(fc.text_export(body(case.get('prompt', 'Attendi.'))), case['id'])

    def test_request_tools_are_replaced_without_changing_model(self):
        data=body(); model=data['model']
        data.update(tools=[{'function':{'name':'shell'}}], functions=['shell'], tool_servers=['remote'],
                    metadata={'skill_id':'forged'}, model_item={'direct':True}, terminal_id='shell', skill_ids=['other'],
                    features={'memory':True,'web_search':True,'code_interpreter':True})
        reasoning.apply_request(data)
        self.assertEqual(data['tool_ids'], ['write_file'])
        self.assertFalse(any(data['features'].values()))
        self.assertEqual(data['model'],model)
        for key in ('tools','functions','metadata','terminal_id','tool_servers','skill_ids','model_item'):
            self.assertNotIn(key,data)

    def test_literal_tool_instruction_does_not_conflict_with_bound_arguments(self):
        data=body()
        reasoning.apply_request(data)
        instructions='\n'.join(m['content'] for m in data['messages'] if m['role']=='system')
        self.assertIn('write_file senza argomenti',instructions)
        self.assertNotIn('con il contenuto completo richiesto',instructions)
        self.assertNotIn('Argomenti:',instructions)
        self.assertEqual(fc.file_instruction(fc.requested_file(data)),fc.SKILL_FILE_INSTRUCTION)
        ordinary=body('Crea un PDF con questo testo: prova.')
        reasoning.apply_request(ordinary)
        self.assertIn('con il contenuto completo richiesto',fc.file_instruction(fc.requested_file(ordinary)))

    def test_standalone_installed_sources(self):
        for source in (pins.file_tool_source(), pins.budget_source()):
            with patch.dict(sys.modules, {'file_contract':None, 'reasoning':None, 'calculator':None}):
                namespace={}; exec(compile(source,'installed','exec'),namespace)
            self.assertEqual(namespace['text_export'](body())['content'],'Testo.')


class Boundaries(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        writer.WRITTEN.clear(); writer.IN_FLIGHT.clear(); loop.ACTIVE.clear()
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store=diagnostics.Store(Path(self.temp.name)/'diag')

    def kw(self,prompt=None):
        data=body(prompt); contract=fc.requested_file(data)
        return {'__user__':{'id':'fixture'}, '__messages__':data['messages'],
                '__metadata__':{'message_id':'reply','chat_id':'chat','earendel_file_contract':contract}}

    async def test_resolved_skill_schema_does_not_advertise_bound_input_arguments(self):
        data=body();contract=fc.requested_file(data)
        metadata={'chat_id':'chat','message_id':'reply','earendel_file_contract':contract,
                  'earendel_skill_request':request()}
        spec={'type':'function','function':{'name':'write_file','parameters':{
            'type':'object','properties':{'path':{'type':'string'},'content':{'type':'string'}}}}}
        generic={'tools':[spec]}
        self.assertIs(await budget.Filter().request(generic,__metadata__={}),generic)
        self.assertIn('content',generic['tools'][0]['function']['parameters']['properties'])
        resolved=await budget.Filter().request({'tools':[spec]},__metadata__=metadata)
        self.assertEqual(resolved['tools'][0]['function']['parameters'],
                         {'type':'object','properties':{},'additionalProperties':False})
        self.assertEqual(resolved['tools'][0]['function']['name'],'write_file')
        self.assertIn('content',spec['function']['parameters']['properties'])
        for invalid in ({'tools':[]},{'tools':[spec,spec]},
                        {'tools':[{'type':'function','function':{'name':'shell'}}]}):
            with self.assertRaises(ValueError):
                await budget.Filter().request(invalid,__metadata__=metadata)
        with self.assertRaises(ValueError):
            await budget.Filter().request({'tools':[spec]},__metadata__={**metadata,
                'earendel_skill_request':request('different')})

    async def test_writer_exact_arguments_deferred_event_and_concurrency(self):
        event=AsyncMock()
        with patch.object(writer,'store',AsyncMock(return_value='one')) as store:
            a,b=await asyncio.gather(*[writer.Tools().write_file('nota.txt','Testo.',__event_emitter__=event,**self.kw()) for _ in range(2)])
        self.assertEqual(a,b); store.assert_awaited_once(); event.assert_not_awaited()
        self.assertEqual(json.loads(a)['skill_id'],fc.SKILL_ID)

    async def test_omitted_content_binds_original_block_only_for_skill(self):
        kw=self.kw(FIXTURES[-1]['prompt'])
        with patch.object(writer,'store',AsyncMock(return_value='bound')) as store:
            result=json.loads(await writer.Tools().write_file(**kw))
            self.assertTrue(result['ok']);self.assertEqual(store.await_args.args[1],b'A'*4096)
            wrong=json.loads(await writer.Tools().write_file('limite.txt','A'*4095,**kw))
            self.assertEqual(wrong['skill_error'],'input_mismatch')
        with patch.object(writer,'store',AsyncMock()) as store:
            result=await writer.Tools().write_file('a.txt',__user__={'id':'fixture'})
            self.assertIn('manca il contenuto',result);store.assert_not_awaited()

    async def test_wrong_args_and_forged_metadata_never_store(self):
        with patch.object(writer,'store',AsyncMock()) as store:
            for name,text in (('a.pdf','Testo.'),('nota.txt','Wrong'),('../nota.txt','Testo.')):
                self.assertEqual(json.loads(await writer.Tools().write_file(name,text,**self.kw()))['skill_error'],'input_mismatch')
            for key in ('skill_version','skill_id','content'):
                kw=self.kw(); kw['__metadata__']['earendel_file_contract'][key]='forged'
                self.assertFalse(json.loads(await writer.Tools().write_file('nota.txt','Testo.',**kw))['ok'])
            kw=self.kw(); kw.pop('__messages__')
            self.assertFalse(json.loads(await writer.Tools().write_file('nota.txt','Testo.',**kw))['ok'])
            store.assert_not_awaited()

    async def test_same_identity_changed_input_conflicts_new_identity_succeeds(self):
        with patch.object(writer,'store',AsyncMock(side_effect=['one','two'])) as store:
            await writer.Tools().write_file('nota.txt','Testo.',**self.kw())
            kw=self.kw(request('New'))
            denied=json.loads(await writer.Tools().write_file('nota.txt','New',**kw))
            self.assertEqual(denied['skill_error'],'input_mismatch')
            kw['__metadata__']['message_id']='new'
            self.assertEqual(json.loads(await writer.Tools().write_file('nota.txt','New',**kw))['file']['id'],'two')
            self.assertEqual(store.await_count,2)

    async def test_store_failure_cancellation_and_recovery(self):
        with patch.object(writer,'store',AsyncMock(side_effect=OSError('private path'))):
            self.assertEqual(json.loads(await writer.Tools().write_file('nota.txt','Testo.',**self.kw()))['skill_error'],'storage_failed')
        self.assertFalse(writer.IN_FLIGHT)
        started=asyncio.Event()
        async def wait(*a): started.set(); await asyncio.Event().wait()
        with patch.object(writer,'store',wait):
            task=asyncio.create_task(writer.Tools().write_file('nota.txt','Testo.',**self.kw()))
            await started.wait(); task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
        self.assertFalse(writer.IN_FLIGHT)
        with patch.object(writer,'store',AsyncMock(return_value='new')):
            self.assertTrue(json.loads(await writer.Tools().write_file('nota.txt','Testo.',**self.kw()))['ok'])

    async def test_download_content_oracle_rejects_consistent_wrong_receipt(self):
        for content in ('Testo.','Wrong','Testo.\n'):
            message,payload,card=proof(content)
            async def get(method,path,*a,**kw):
                return (200,{},payload) if path.endswith('/content') else (200,{},json.dumps({'filename':card['name'],'meta':card}).encode())
            with patch.object(loop,'exchange',get):
                found=await loop.verify_file_message(message,fc.requested_file(body()),{})
            self.assertEqual(found,[card] if content=='Testo.' else None)

    async def test_verification_faults_old_cards_and_multiple_ids(self):
        for fault in ('403','404','name','mime','size','hash','utf8','call','status','old','multiple','version'):
            message,payload,card=proof(); metadata={'filename':card['name'],'meta':dict(card)}
            status=200
            if fault in ('403','404'):status=int(fault)
            elif fault=='name':metadata['filename']='wrong.txt'
            elif fault=='mime':metadata['meta']['content_type']='application/pdf'
            elif fault=='size':metadata['meta']['size']=1
            elif fault=='hash':payload=b'X'*len(payload)
            elif fault=='utf8':payload=b'\xff'*len(payload)
            elif fault=='call':message['output'][1]['call_id']='unknown'
            elif fault=='status':message['output'][1]['status']='failed'
            elif fault=='old':message['output']=[]; message['files']=[card]
            elif fault=='multiple':
                more=proof(ident='two')[0]['output']; more[0]['call_id']=more[1]['call_id']='d'; message['output']+=more
            elif fault=='version':message['output'][1]['output']=message['output'][1]['output'].replace('1.0.0','9.0.0')
            async def get(method,path,*a,**kw):
                return (status,{},payload) if path.endswith('/content') else (200,{},json.dumps(metadata).encode())
            with self.subTest(fault=fault),patch.object(loop,'exchange',get):
                self.assertIsNone(await loop.verify_file_message(message,fc.requested_file(body()),{}))

    async def test_filter_frozen_payload_and_upstream_tool_bypass(self):
        metadata={'chat_id':'chat','message_id':'reply','tool_servers':['outside']}
        data=body(FIXTURES[1]['prompt'])
        result=await budget.Filter().inlet(data,__metadata__=metadata)
        self.assertEqual(metadata['earendel_file_contract']['content'],FIXTURES[1]['expected'])
        self.assertEqual(fc.text_export({'user_message':metadata['earendel_skill_request']})['content'],FIXTURES[1]['expected'])
        self.assertNotIn(FIXTURES[1]['expected'],json.dumps(result,ensure_ascii=False))
        self.assertNotIn('tool_servers',metadata)
        with self.assertRaises(ValueError):await budget.Filter().inlet({**body(),'tools':[]},__metadata__=metadata)
        with patch.object(budget,'fit_messages',return_value=([{'role':'user','content':request('truncated')}],'changed')):
            with self.assertRaises(ValueError):await budget.Filter().inlet(body(),__metadata__=metadata)

    async def test_invalid_request_does_not_dispatch_or_load_model(self):
        class Sink:
            def write(self,data):self.data=data
            async def drain(self):pass
        sink=Sink()
        with patch.object(loop,'single_forward') as forward,patch.object(loop,'pin_chat_model') as pin:
            await loop.complete_traced(sink,'/api/chat/completions',{},json.dumps(body(request(''))).encode(),diagnostics.Trace(store=self.store))
            forward.assert_not_called();pin.assert_not_called()
        self.assertTrue(sink.data.startswith(b'HTTP/1.1 400'))

    async def rejected_native_turn(self, change=None, owner='fixture', auth=None, api_fault=None):
        # The native composer keeps the local error ID as the next parent.
        # Simulate the authenticated storage API, never a model or real chat.
        previous = {'id':'prior', 'role':'assistant', 'parentId':'root',
                    'childrenIds':['sibling'], 'content':'Analisi precedente',
                    'files':[{'id':'rea-archive','name':'analisi-rea.zip'}], 'done':True}
        saved = {'title':'Existing', 'messages':[], 'history':{'currentId':'prior','messages':{
            'root':{'id':'root','role':'user','content':'Analizza','parentId':None,'childrenIds':['prior']},
            'prior':previous,
            'sibling':{'id':'sibling','role':'user','content':'Other branch','parentId':'prior','childrenIds':[]}}}}
        original = json.loads(json.dumps(saved))
        data = {**body(request('')), 'assistant_message_id':'rejected-assistant',
                'user_message':{'id':'rejected-user','role':'user','content':request(''),
                                'parentId':'prior','childrenIds':['forged-child']}}
        if change:
            change(data, saved)
        writes=[]; forwards=[]
        async def exchange(method,path,headers,payload,**kw):
            if path=='/api/v1/auths/':
                if api_fault=='auth': return 403,{},b'{}'
                return 200,{},b'{"id":"fixture"}'
            if path=='/api/v1/chats/chat':
                if api_fault=='load': return 404,{},b'{}'
                if api_fault=='malformed': return 200,{},b'[]'
                if method=='POST':
                    writes.append(json.loads(payload))
                    if api_fault=='save': return 503,{},b'{}'
                    saved.update(json.loads(payload)['chat'])
                return 200,{},json.dumps({'id':'chat','user_id':owner,'chat':saved}).encode()
            if path=='/api/chat/completions':
                forwarded=json.loads(payload); forwards.append(forwarded)
                user=forwarded['user_message']; ident=forwarded['assistant_message_id']
                history=saved['history']; messages=history['messages']
                messages[user['parentId']]['childrenIds'].append(user['id'])
                messages[user['id']]={**user,'childrenIds':[ident]}
                messages[ident]={'id':ident,'role':'assistant','parentId':user['id'],
                                 'childrenIds':[],'content':'Creato','done':True,
                                 'files':[{'id':'new-txt','name':'nota.txt'}]}
                history['currentId']=ident
                return 200,{},b'{"status":true,"chat_id":"chat","task_ids":[]}'
            self.fail('Unexpected API route '+method+' '+path)
        class Sink:
            def write(self,value):self.data=value
            async def drain(self):pass
        async def forward(raw,sender,*args,**kw):
            ident,_,_=loop.ids_of(raw)
            loop.ACTIVE[ident]={'deadline':time.monotonic()+60}
            try:
                return await sender(),True
            finally:
                loop.ACTIVE.pop(ident,None)
        sink=Sink(); headers={'authorization':'Bearer fixture'} if auth is None else auth
        with patch.object(loop,'exchange',exchange),patch.object(loop,'single_forward',forward), \
             patch.object(loop,'skill_readiness',AsyncMock(return_value=True)), \
             patch.object(loop,'pin_chat_model') as pin:
            await loop.complete_traced(sink,'/api/chat/completions',headers,
                                      json.dumps(data).encode(),diagnostics.Trace(store=self.store))
            self.assertTrue(sink.data.startswith(b'HTTP/1.1 400'))
            self.assertEqual(json.loads(sink.data.split(b'\r\n\r\n',1)[1])['detail'],fc.SKILL_INPUT_ERROR)
            self.assertEqual(forwards,[]); pin.assert_not_called()
            return saved,original,data,writes,exchange,forward,Sink,headers

    async def test_native_rejected_txt_then_success_keeps_connected_history(self):
        saved,original,data,writes,exchange,forward,Sink,headers=await self.rejected_native_turn()
        history=saved['history']; messages=history['messages']
        self.assertIn('rejected-assistant',messages)
        error=messages['rejected-assistant']
        self.assertTrue(error['done']); self.assertEqual(error['error']['content'],fc.SKILL_INPUT_ERROR)
        self.assertEqual(error['content'],''); self.assertEqual(error['files'],[])
        self.assertEqual(error['output'],[])
        self.assertEqual(messages['prior']['files'],original['history']['messages']['prior']['files'])
        self.assertEqual(messages['prior']['childrenIds'],['sibling','rejected-user'])
        self.assertEqual(messages['sibling'],original['history']['messages']['sibling'])
        self.assertEqual(messages['rejected-user']['childrenIds'],['rejected-assistant'])
        with patch.object(loop,'exchange',exchange):
            self.assertTrue(await loop.persist_skill_rejection(data,headers,fc.SKILL_INPUT_ERROR))
        self.assertEqual(saved['history']['messages']['prior']['childrenIds'],['sibling','rejected-user'])
        next_turn={**body(),'assistant_message_id':'next-assistant','user_message':{
            'id':'next-user','role':'user','content':request(),'parentId':'rejected-assistant'}}
        with patch.object(loop,'exchange',exchange),patch.object(loop,'single_forward',forward), \
             patch.object(loop,'skill_readiness',AsyncMock(return_value=True)),patch.object(loop,'pin_chat_model'):
            sink=Sink()
            await loop.complete_traced(sink,'/api/chat/completions',headers,json.dumps(next_turn).encode(),
                                      diagnostics.Trace(store=self.store))
        self.assertTrue(sink.data.startswith(b'HTTP/1.1 200'))
        with patch.object(loop,'exchange',exchange):
            self.assertTrue(await loop.persist_skill_rejection(data,headers,fc.SKILL_INPUT_ERROR))
        self.assertEqual(saved['history']['currentId'],'next-assistant')
        # Reload the exact serialized API state, as on reopening the chat.
        saved=json.loads(json.dumps(saved)); history=saved['history']; messages=history['messages']
        branch=[]; current=history['currentId']
        while current:
            self.assertNotIn(current,branch)
            branch.append(current); current=messages[current]['parentId']
        self.assertEqual(branch,['next-assistant','next-user','rejected-assistant','rejected-user','prior','root'])

    async def test_native_rejected_txt_untrusted_identity_never_writes(self):
        variants=[('missing assistant',lambda d,s:(d.pop('assistant_message_id'),d.pop('id'))),
                  ('missing user',lambda d,s:d.pop('user_message')),
                  ('missing user id',lambda d,s:d['user_message'].pop('id')),
                  ('unknown parent',lambda d,s:d['user_message'].update(parentId='missing')),
                  ('cycle',lambda d,s:s['history']['messages']['root'].update(parentId='prior')),
                  ('collision',lambda d,s:d.update(assistant_message_id='prior')),
                  ('user collision',lambda d,s:d['user_message'].update(id='sibling')),
                  ('missing parent',lambda d,s:d['user_message'].pop('parentId')),
                  ('same IDs',lambda d,s:d['user_message'].update(id='rejected-assistant')),
                  ('first turn',lambda d,s:d.pop('chat_id'))]
        for label,change in variants:
            with self.subTest(case=label):
                saved,original,data,writes,*_=await self.rejected_native_turn(change)
                self.assertEqual(writes,[])
                self.assertNotIn('rejected-assistant',saved['history']['messages'])
        for owner,auth in [('someone-else',None),('fixture',{})]:
            with self.subTest(owner=owner,auth=auth):
                saved,original,data,writes,*_=await self.rejected_native_turn(owner=owner,auth=auth)
                self.assertEqual(writes,[]); self.assertEqual(saved,original)

    async def test_native_rejected_txt_api_failure_still_never_dispatches(self):
        for fault in ('auth','load','malformed','save'):
            with self.subTest(fault=fault):
                saved,original,data,writes,*_=await self.rejected_native_turn(api_fault=fault)
                self.assertEqual(saved,original)
                self.assertEqual(len(writes),1 if fault=='save' else 0)

    async def test_native_rejection_readback_detects_unpublished_error(self):
        saved,original,data,writes,exchange,_,_,headers=await self.rejected_native_turn()
        reads=0
        async def stale(method,path,*args,**kw):
            nonlocal reads
            status,meta,payload=await exchange(method,path,*args,**kw)
            if method=='GET' and path=='/api/v1/chats/chat':
                reads+=1
                if reads==2:
                    result=json.loads(payload)
                    result['chat']['history']['messages']['rejected-assistant']['error']=None
                    payload=json.dumps(result).encode()
            return status,meta,payload
        with patch.object(loop,'exchange',stale):
            self.assertFalse(await loop.persist_skill_rejection(data,headers,fc.SKILL_INPUT_ERROR))
        self.assertEqual(reads,2)

    async def test_native_first_turn_creates_owned_chat_once_before_dispatch(self):
        data=body();data.pop('chat_id');data['user_message']={'id':'user-message','role':'user','content':request()}
        class Sink:
            def write(self,value):self.data=value
            async def drain(self):pass
        calls=[]
        async def exchange(method,path,headers,payload,**kw):
            calls.append((path,json.loads(payload)))
            await asyncio.sleep(.01)
            if path=='/api/v1/chats/new':return 200,{},b'{"id":"owned-chat"}'
            return 200,{},b'{"chat_id":"owned-chat","task_ids":[]}'
        auth={'authorization':'Bearer fixture'}
        with patch.object(loop,'skill_readiness',AsyncMock(return_value=True)),patch.object(loop,'exchange',exchange),patch.object(loop,'pin_chat_model'):
            await asyncio.gather(*[loop.complete_traced(Sink(),'/api/chat/completions',auth,json.dumps(data).encode(),diagnostics.Trace(store=self.store)) for _ in range(2)])
        self.assertEqual([c[0] for c in calls],['/api/v1/chats/new','/api/chat/completions'])
        self.assertEqual(calls[-1][1]['chat_id'],'owned-chat')
        loop.ACTIVE.clear()
        with patch.object(loop,'skill_readiness',AsyncMock(return_value=False)),patch.object(loop,'exchange',AsyncMock()) as exchange,patch.object(loop,'pin_chat_model') as pin:
            await loop.complete_traced(Sink(),'/api/chat/completions',auth,json.dumps(data).encode(),diagnostics.Trace(store=self.store))
            exchange.assert_not_awaited();pin.assert_not_called()

    async def test_readiness_stale_tools_model_settings_and_missing_model(self):
        data=body()
        async def get(method,path,*a,**kw):
            result=({'content':pins.file_tool_source()} if 'tools/id' in path else
                    {'content':pins.budget_source()} if 'functions/id' in path else
                    pins.model_body(data['model'],True,True) if 'models/model' in path else {'id':'fixture'})
            return 200,{},json.dumps(result).encode()
        auth={'authorization':'Bearer fixture'}
        with patch.object(loop,'exchange',get),patch.object(diagnostics,'sample',return_value={'service_available':True,'model_downloaded':True}):
            self.assertTrue(await loop.skill_readiness(data,auth))
        with patch.object(loop,'exchange',get),patch.object(diagnostics,'sample',return_value={'service_available':True,'model_downloaded':False}):
            self.assertFalse(await loop.skill_readiness(data,auth))
        with patch.object(loop,'exchange',AsyncMock(return_value=(200,{},b'{"content":"stale"}'))):
            self.assertFalse(await loop.skill_readiness(data,auth))
        self.assertFalse(await loop.skill_readiness(data,{}))

    async def test_cancellation_between_verification_stop_and_publication(self):
        turn={};reasoning.attach_decision(turn,body(),time.monotonic())
        async def stop(t):t['cancelled']=True;return True
        with patch.object(loop,'verify_file_message',AsyncMock(return_value=[proof()[2]])),patch.object(loop,'stop_provider',stop),patch.object(loop,'declare_message',AsyncMock()) as publish:
            self.assertTrue(await loop.finish_file(turn,{},'chat','reply',proof()[0]))
            publish.assert_not_awaited()
        turn={};reasoning.attach_decision(turn,body(),time.monotonic())
        with patch.object(loop,'verify_file_message',AsyncMock(return_value=[proof()[2]])),patch.object(loop,'stop_provider',AsyncMock(return_value=True)),patch.object(loop,'declare_message',AsyncMock(return_value=True)):
            await loop.finish_file(turn,{},'chat','reply',proof()[0])
        self.assertEqual(turn['outcome'],'risposta')

    async def test_publication_guard_and_event_failure(self):
        for when in ('read','store','event'):
            turn={};calls=[]
            async def exchange(method,path,*a,**kw):
                calls.append(method)
                if method=='GET':
                    if when=='read':turn['cancelled']=True
                    return 200,{},json.dumps({'chat':{'history':{'messages':{'reply':{}}}}}).encode()
                if len(calls)==2:
                    if when=='store':turn['cancelled']=True
                    return 200,{},b'{}'
                return 500,{},b'false'
            with patch.object(loop,'exchange',exchange):
                self.assertFalse(await loop.declare_message('chat','reply',{},'done',files=[proof()[2]],guard=turn))
            self.assertEqual(len(calls),{'read':1,'store':2,'event':3}[when])

    async def test_verified_files_event_order_and_cancel_clears_cards(self):
        for cancelled in (False, True):
            turn={};events=[]
            async def exchange(method,path,headers,payload,**kw):
                if method=='GET':
                    return 200,{},json.dumps({'chat':{'history':{'messages':{'reply':proof()[0]}}}}).encode()
                value=json.loads(payload);events.append(value)
                if 'chat' in value:return 200,{},b'{}'
                if value['type']=='chat:message:files' and cancelled:turn['cancelled']=True
                return 200,{},b'true'
            with patch.object(loop,'exchange',exchange):
                result=await loop.declare_message('chat','reply',{},'verified',files=[proof()[2]],guard=turn,file_event=True)
                self.assertEqual(result,not cancelled)
                self.assertIn('chat',events[0])
                self.assertEqual(events[1]['type'],'chat:message:files')
                self.assertEqual(len(events),2 if cancelled else 3)
                if not cancelled:self.assertEqual(events[2]['type'],'chat:completion')
                # Cancellation recovery clears a partially published card using the same UI event.
                await loop.declare_message('chat','reply',{},loop.CANCELLED,files=[],file_event=True)
                self.assertEqual(events[-2],{'type':'chat:message:files','data':{'files':[]}})
                self.assertEqual(events[-1]['data']['files'],[])

    async def test_saved_receipt_replay_and_interrupted_attempt_do_not_forward(self):
        class Sink:
            def write(self,data):self.data=data
            async def drain(self):pass
        for saved,valid in ((proof()[0],True),(proof()[0],False),({'content':'interrupted'},False)):
            sink=Sink()
            with patch.object(loop,'fetch_message',AsyncMock(return_value=saved)),patch.object(loop,'verify_file_message',AsyncMock(return_value=[proof()[2]] if valid else None)),patch.object(loop,'declare_message',AsyncMock(return_value=True)),patch.object(loop,'single_forward') as forward,patch.object(loop,'pin_chat_model'):
                await loop.complete_traced(sink,'/api/chat/completions',{},json.dumps(body()).encode(),diagnostics.Trace(store=self.store))
                forward.assert_not_called()

    async def test_no_retry_after_failed_tool_result_or_invalid_receipt(self):
        cases=[proof('wrong')[0],{'done':True,'output':[{'type':'function_call_output','output':json.dumps({'ok':False,'skill_error':'storage_failed'})}]}]
        for message in cases:
            turn={'provider_tasks':set(),'cancelled':False};reasoning.attach_decision(turn,body(),time.monotonic())
            with patch.object(loop,'wait_message',AsyncMock(return_value=message)),patch.object(loop,'verify_file_message',AsyncMock(return_value=None)),patch.object(loop,'stop_provider',AsyncMock(return_value=True)),patch.object(loop,'declare_message',AsyncMock(return_value=True)),patch.object(loop,'exchange',AsyncMock()) as exchange:
                await loop.recall(body(),{},'chat','reply','fixture',turn)
                exchange.assert_not_awaited()
            self.assertEqual(turn['outcome'],'fallita')

    async def test_verification_expiry_never_dispatches_corrective_continuation(self):
        turn={'provider_tasks':set(),'cancelled':False};reasoning.attach_decision(turn,body(),time.monotonic())
        async def finish(*args):turn['deadline']=time.monotonic()-1;return False
        with patch.object(loop,'wait_message',AsyncMock(return_value={'done':True,'output':[]})),patch.object(loop,'finish_file',finish),patch.object(loop,'stop_provider',AsyncMock(return_value=True)),patch.object(loop,'declare_message',AsyncMock(return_value=True)),patch.object(loop,'exchange',AsyncMock()) as exchange:
            await loop.recall(body(),{},'chat','reply','fixture',turn)
            exchange.assert_not_awaited()
        self.assertEqual(turn['outcome'],'fallita')
        self.assertEqual(turn['notice'],loop.FILE_FAILURE)

    async def test_file_attempt_waits_for_observable_owned_task_completion(self):
        empty={'done':True,'content':'','output':[],'usage':{'completion_tokens':25}}
        repeated={**empty,'usage':{'completion_tokens':26}}
        self.assertEqual(loop.snapshot(empty),loop.snapshot(repeated))
        unavailable=[(503,{},b'{"task_ids":[]}'),(200,{},b'{}'),
                     (200,{},b'{"task_ids":null}'),(200,{},b'{"task_ids":[7]}'),
                     (200,{},b'not-json'),OSError('fixture unavailable')]
        for observation,first_attempt in ((observation,first) for observation in unavailable for first in (False,True)):
            with self.subTest(observation=str(observation),first_attempt=first_attempt):
                turn={'file_contract':fc.requested_file(body()),'kind':'tool',
                      'deadline':time.monotonic()+90,'file_attempt_tasks':{'correction'}}
                exchange=AsyncMock(side_effect=[(200,{},b'{"task_ids":["correction"]}'),
                    observation,(200,{},b'{"task_ids":["unrelated"]}')])
                with patch.object(loop,'fetch_message',AsyncMock(return_value=repeated)) as fetch,\
                     patch.object(loop,'exchange',exchange),patch.object(loop.asyncio,'sleep',AsyncMock()) as sleep:
                    result=await loop.wait_message('chat','reply',{},None if first_attempt else loop.snapshot(empty),turn)
                self.assertEqual(result,repeated)
                self.assertEqual(exchange.await_count,3)
                self.assertEqual(sleep.await_count,2)
                self.assertEqual(fetch.await_count,4)  # Read again after observed completion.
                for call in exchange.await_args_list:
                    self.assertEqual(call.args[:2],('GET','/api/tasks/chat/chat'))

    async def test_single_correction_identical_failure_or_verified_success_before_deadline(self):
        empty={'done':True,'content':'','output':[]}
        for successful in (False,True):
            with self.subTest(successful=successful):
                valid,payload,card=proof()
                turn={'provider_tasks':{'first'},'cancelled':False}
                reasoning.attach_decision(turn,body(),time.monotonic())
                deadline=turn['deadline']; posts=[]; observed={'completed':False}
                async def fetch(*args):
                    return valid if successful and observed['completed'] else dict(empty)
                async def exchange(method,path,headers,raw,**kwargs):
                    if method=='POST':
                        self.assertEqual(path,'/api/chat/completions')
                        posts.append(json.loads(raw))
                        return 200,{},b'{"task_ids":["correction"]}'
                    if path=='/api/tasks/chat/chat':
                        if 'correction' in turn['provider_tasks']:
                            observed['completed']=True
                        return 200,{},b'{"task_ids":[]}'
                    if path=='/api/v1/files/one':
                        return 200,{},json.dumps({'filename':card['name'],
                            'meta':{'size':card['size'],'content_type':card['content_type']}}).encode()
                    self.assertEqual(path,'/api/v1/files/one/content')
                    return 200,{},payload
                with patch.object(loop,'fetch_message',fetch),patch.object(loop,'exchange',exchange),\
                     patch.object(loop,'stop_provider',AsyncMock(return_value=True)),\
                     patch.object(loop,'declare_message',AsyncMock(return_value=True)) as publish:
                    await loop.recall(body(),{},'chat','reply','fixture',turn)
                self.assertEqual(len(posts),1)
                self.assertEqual(posts[0]['id'],'reply')
                self.assertEqual(posts[0]['assistant_message_id'],'reply')
                self.assertEqual(turn['deadline'],deadline)
                self.assertLess(time.monotonic(),deadline)
                self.assertEqual(turn['outcome'],'risposta' if successful else 'fallita')
                self.assertEqual(publish.await_args.kwargs['files'],[card] if successful else [])
                if not successful:self.assertEqual(turn['notice'],loop.FILE_FAILURE)

    async def test_first_file_completion_waits_for_final_receipt_without_correction(self):
        empty={'done':True,'content':'','output':[]}
        valid,payload,card=proof()
        turn={'provider_tasks':{'first'},'cancelled':False}
        reasoning.attach_decision(turn,body(),time.monotonic())
        observed={'checks':0}
        async def fetch(*args):
            return valid if observed['checks']>=2 else dict(empty)
        async def exchange(method,path,headers,raw,**kwargs):
            self.assertEqual(method,'GET')  # No premature corrective inference.
            if path=='/api/tasks/chat/chat':
                observed['checks']+=1
                return 200,{},b'{"task_ids":["first"]}' if observed['checks']==1 else b'{"task_ids":[]}'
            if path=='/api/v1/files/one':
                return 200,{},json.dumps({'filename':card['name'],
                    'meta':{'size':card['size'],'content_type':card['content_type']}}).encode()
            self.assertEqual(path,'/api/v1/files/one/content')
            return 200,{},payload
        with patch.object(loop,'fetch_message',fetch),patch.object(loop,'exchange',exchange),\
             patch.object(loop.asyncio,'sleep',AsyncMock()),\
             patch.object(loop,'stop_provider',AsyncMock(return_value=True)),\
             patch.object(loop,'declare_message',AsyncMock(return_value=True)) as publish:
            await loop.recall(body(),{},'chat','reply','fixture',turn)
        self.assertEqual(observed['checks'],2)
        self.assertEqual(turn['outcome'],'risposta')
        self.assertEqual(publish.await_args.kwargs['files'],[card])

    async def test_diagnostic_allowlist_drops_payload_and_false_identity(self):
        trace=diagnostics.Trace(store=self.store)
        trace.skill={'skill_id':fc.SKILL_ID,'skill_version':fc.SKILL_VERSION}
        trace.emit('error',skill_reason='input_mismatch',content='PRIVATE',filename='PRIVATE.txt',sha256='f'*64)
        trace.finish('failed')
        events,_=self.store.read();self.assertEqual(events[-1]['skill_id'],fc.SKILL_ID)
        self.assertNotIn('PRIVATE',json.dumps(events));self.assertNotIn('sha256',json.dumps(events))
        self.assertEqual(diagnostics.clean({'skill_id':'private','skill_version':'secret','skill_reason':'exception text'}),{})


if __name__=='__main__':unittest.main()
