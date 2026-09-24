import sys,json,time,uuid,urllib.request,hashlib,socket
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/'output/delivery'))
import probe_live as p
p.PORT=int(sys.argv[1]) if len(sys.argv)>1 else 47323
out=Path('docs/validation/ear-001');t=p.sign_in();live=p.LiveSocket(t)
cid,title=p.new_chat(t)
u,a,q,r=[str(uuid.uuid4()) for _ in range(4)]
procedure='Procedimento di prova EAR-001. Scalda 200 ml di acqua. Lascia il tè in infusione per tre minuti. Codice TE-314.'
prompt='Generami un pdf con il procedimento spiegato prima e mettilo sul desktop.'
messages={u:{'id':u,'role':'user','content':'Descrivi il procedimento della prova TE-314.','parentId':None,'childrenIds':[a]},a:{'id':a,'role':'assistant','content':procedure,'done':True,'parentId':u,'childrenIds':[q],'model':p.MODEL},q:{'id':q,'role':'user','content':prompt,'parentId':a,'childrenIds':[r]},r:{'id':r,'role':'assistant','content':'','done':False,'parentId':q,'childrenIds':[],'model':p.MODEL}}
status,_=p.http('POST','/api/v1/chats/'+cid,{'chat':{'title':'EAR-001 '+title,'models':[p.MODEL],'history':{'messages':messages,'currentId':r},'messages':list(messages.values())}},t);assert status==200
body={'id':r,'chat_id':cid,'model':p.MODEL,'session_id':live.sid,'messages':[{'role':m['role'],'content':m['content']} for m in list(messages.values())[:-1]],'stream':True,'tool_ids':['write_file'],'features':{'web_search':False,'memory':False},'params':{'temperature':0}}
start=time.monotonic();status,ack=p.http('POST','/api/chat/completions',body,t);print('ACK',status,ack,flush=True)
packets=[];live.sock.settimeout(.4)
while time.monotonic()-start<100:
 try:
  packet=live._take()
  if packet=='2':p.ws_send(live.sock,'3');continue
  if cid in packet:packets.append(packet)
 except (TimeoutError,socket.timeout):pass
 status,data=p.http('GET','/api/v1/chats/'+cid,token=t)
 answer=data['chat']['history']['messages'].get(r,{})
 status,health=p.http('GET','/earendel/task-loop')
 if time.monotonic()-start>2 and not health.get('turns') and answer.get('done'):break
live.close()
row={'chat_id':cid,'message_id':r,'elapsed':time.monotonic()-start,'answer':answer,'health':health}
(out/'live-pdf.json').write_text(json.dumps(row,ensure_ascii=False,indent=2));(out/'live-events.json').write_text(json.dumps(packets,ensure_ascii=False,indent=2))
print(json.dumps(row,ensure_ascii=False,indent=2),flush=True)
for f in answer.get('files',[]):
 req=urllib.request.Request(f'http://127.0.0.1:{p.PORT}/api/v1/files/{f["id"]}/content',headers={'Authorization':'Bearer '+t})
 with urllib.request.urlopen(req) as res:pdf=res.read()
 (out/'live-procedure.pdf').write_bytes(pdf)
 print('download',len(pdf),hashlib.sha256(pdf).hexdigest(),flush=True)
