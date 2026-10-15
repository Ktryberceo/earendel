import json,os,platform,signal,sys,time,unittest,hashlib
from pathlib import Path
root=Path('/qualify');os.chdir(root);sys.path.insert(0,str(root/'tests'));sys.path.insert(0,str(root))
excluded_modules={'test_developer_large_context':'requires retained native-history/raw evidence outside the copied portable source','test_developer_context_feedback':'requires retained native-history/raw evidence outside the copied portable source','test_developer_jobs':'mixed real macOS compiler/sandbox integration plus retained historical-source fixture dependencies; whole module deferred to HOST/final bundled'}
excluded_ids={'test_developer_python_diagnostics.PythonDiagnosticsTests.test_frozen_full_actual_eight_test_stderr_preserved_read_only':'requires retained native stderr evidence outside copied portable source','test_developer_sessions.SessionTests.test_selected_real_node_backend_is_proxied_stopped_and_recovered':'real OwnedAPI requires macOS sandbox and Node; not a portable Linux test','test_developer_sessions.SessionTests.test_shutdown_attempts_every_owned_api_and_retains_failed_cleanup_for_retry':'real OwnedAPI setup requires macOS sandbox and Node','test_developer_workspace.ClosedAdmission.test_failed_probe_never_executes_source_and_recovers':'positive Darwin sandbox probe ordering; Linux fails closed at sandbox admission earlier'}
modules=sorted(p.stem for p in (root/'tests').glob('test_*.py') if p.stem.startswith(('test_developer_','test_frontend_')) and p.stem not in excluded_modules)
loader=unittest.TestLoader()
def flatten(suite):
 for item in suite:
  if isinstance(item,unittest.TestSuite):yield from flatten(item)
  else:yield item
alltests=[t for module in modules for t in flatten(loader.loadTestsFromName(module))]
selected=[t for t in alltests if t.id() not in excluded_ids]
class Result(unittest.TextTestResult):
 def __init__(self,*a,**k):super().__init__(*a,**k);self.rows=[]
 def startTest(self,test):
  super().startTest(test);self.started=time.monotonic();signal.alarm(45)
 def stopTest(self,test):
  signal.alarm(0);super().stopTest(test)
 def record(self,test,status,detail=None):self.rows.append({'id':test.id(),'status':status,'seconds':round(time.monotonic()-self.started,6),'detail':detail})
 def addSuccess(self,test):super().addSuccess(test);self.record(test,'PASS')
 def addSkip(self,test,reason):super().addSkip(test,reason);self.record(test,'SKIP',reason)
 def addFailure(self,test,err):super().addFailure(test,err);self.record(test,'FAIL',self._exc_info_to_string(err,test))
 def addError(self,test,err):super().addError(test,err);self.record(test,'ERROR',self._exc_info_to_string(err,test))
 def addSubTest(self,test,subtest,err):
  super().addSubTest(test,subtest,err)
  if err:self.record(subtest,'SUBTEST_FAIL',self._exc_info_to_string(err,test))
def timedout(*_):raise TimeoutError('portable per-test deadline 45 seconds')
signal.signal(signal.SIGALRM,timedout)
start=time.monotonic();result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(unittest.TestSuite(selected))
report={'scope':'source portable Python EAR-102 only; no bundled/macOS/native/signing/inference proof','runtime':sys.version,'os':platform.platform(),'machine':platform.machine(),'executable':sys.executable,'per_test_timeout_seconds':45,'external_command_timeout_seconds':480,'modules':modules,'excluded_modules':excluded_modules,'excluded_ids':excluded_ids,'selected':len(selected),'tests_run':result.testsRun,'passed':sum(r['status']=='PASS' for r in result.rows),'failed':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'seconds':round(time.monotonic()-start,6),'rows':result.rows,'successful_with_declared_skips':result.wasSuccessful(),'node':'not available in selected image; JS suites NOT RUN','bytecode_disabled':sys.dont_write_bytecode,'inherited_bytecode_env':os.environ.get('PYTHONDONTWRITEBYTECODE')}
Path('/qualify/portable-report.json').write_text(json.dumps(report,indent=2)+'\n')
print('PORTABLE_SUMMARY '+json.dumps({k:v for k,v in report.items() if k not in ('rows','modules')}),flush=True)
sys.exit(0 if result.wasSuccessful() else 1)
