import os,sys,json,time,unittest,traceback,hashlib,socket
from pathlib import Path
root=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve();mode=sys.argv[3]
sys.path.insert(0,str(root));sys.path.insert(0,str(root/'tests'));sys.path.insert(0,str(root/'scripts'));os.chdir(root)
blocked=[]
def guard(event,args):
 if event=='socket.connect':
  address=args[1]
  if isinstance(address,tuple) and len(address)>1:
   host,port=address[:2]
   if port in (11434,47321,47322) or host not in ('127.0.0.1','localhost','::1'):
    blocked.append({'event':event,'target':str(address)});raise PermissionError('P1 test guard: shared/external connection forbidden')
 elif event=='subprocess.Popen':
  argv=args[1];parts=[str(x) for x in argv] if isinstance(argv,(list,tuple)) else [str(argv)]
  if any('/Contents/MacOS/Earendel' in x for x in parts) or (parts and Path(parts[0]).name=='open'):
   blocked.append({'event':event,'argv':parts});raise PermissionError('P1 test guard: native app/open forbidden')
sys.addaudithook(guard)
start=time.monotonic();suite=unittest.defaultTestLoader.discover('tests')
class Result(unittest.TextTestResult):
 def __init__(self,*a,**kw):super().__init__(*a,**kw);self.items=[]
 def addSuccess(self,test):super().addSuccess(test);self.items.append({'id':test.id(),'status':'PASS'})
 def addSkip(self,test,reason):super().addSkip(test,reason);self.items.append({'id':test.id(),'status':'SKIP','reason':reason})
runner=unittest.TextTestRunner(verbosity=2,resultclass=Result);result=runner.run(suite)
modules={name:str(getattr(module,'__file__','')) for name,module in list(sys.modules.items()) if getattr(module,'__file__',None) and (Path(module.__file__).resolve().is_relative_to(root/'scripts'))}
report={'mode':mode,'root':str(root),'executable':sys.executable,'python':sys.version,'sys_path':sys.path,'tests_run':result.testsRun,'failures':[{'id':t.id(),'trace':s} for t,s in result.failures],'errors':[{'id':t.id(),'trace':s} for t,s in result.errors],'skipped':[{'id':t.id(),'reason':s} for t,s in result.skipped],'successful':result.wasSuccessful(),'elapsed_seconds':round(time.monotonic()-start,3),'test_results':result.items,'application_imports':modules,'safety_guard_blocked':blocked,'bytecode_disabled':sys.dont_write_bytecode,'bytecode_env':os.environ.get('PYTHONDONTWRITEBYTECODE'),'diagnostics_dir':os.environ.get('EARENDEL_DIAGNOSTICS_DIR')}
out.write_text(json.dumps(report,indent=2)+'\n')
sys.exit(0 if result.wasSuccessful() else 1)
