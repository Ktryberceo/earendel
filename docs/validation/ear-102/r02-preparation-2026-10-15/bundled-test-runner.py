import os,sys,json,time,unittest,traceback,hashlib,socket
from pathlib import Path
root=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve();mode=sys.argv[3]
sys.path.insert(0,str(root));sys.path.insert(0,str(root/'tests'));sys.path.insert(0,str(root/'scripts'));os.chdir(root)
blocked=[]
executed_script_files=set()
expected=json.loads((Path(__file__).parent/'expected-bundled-imports.json').read_text())
def guard(event,args):
 if event=='exec':
  name=getattr(args[0],'co_filename','')
  if name and Path(name).is_absolute() and Path(name).resolve().is_relative_to(root/'scripts'):executed_script_files.add(str(Path(name).resolve()))
 elif event=='socket.connect':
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
report['executed_script_files']=sorted(executed_script_files)
report['import_resource_checks']={name:{'in_final_resource_overlay':name in expected,'sha256':hashlib.sha256(Path(name).read_bytes()).hexdigest(),'expected_sha256':expected.get(name)} for name in sorted(executed_script_files)}
report['import_resource_checks_passed']=bool(executed_script_files) and all(v['in_final_resource_overlay'] and v['sha256']==v['expected_sha256'] for v in report['import_resource_checks'].values())
report['successful']=report['successful'] and report['import_resource_checks_passed']
out.write_text(json.dumps(report,indent=2)+'\n')
sys.exit(0 if report['successful'] else 1)
