import json, sys, os, re, glob
inv = json.load(open(sys.argv[1])); root = sys.argv[2]
G = {
 'A edge proxy': ['task_loop','literal_input','runtime_diagnostics','chat_context','heavy_model','resident_model'],
 'B chat routing': ['chat_agent','chat_commands','reasoning','calculator','file_contract','frontend_prototype','developer_intent','rea_intent','context_budget'],
 'C project runtime': ['developer_runtime','developer_sessions','developer_settings','developer_projects','developer_preview','developer_api'],
 'D jobs loop review': ['developer_jobs','developer_tools','developer_brief','developer_acceptance','developer_variants','developer_memory','developer_skills','developer_review','developer_review_v2','developer_context','developer_python_diagnostics','developer_agents'],
 'E sandbox data': ['developer_workspace','developer_data'],
 'F REA lane': ['rea_job','rea_adapter','rea_contract','prepare_rea_tools'],
 'G verification': ['portable_verification','verify_delivery'],
 'H setup ops': ['prepare_models','pin_chat_models','setup_runner','setup_diagnostics','installer_io','backup_extract','backup_state','check_backup','check_model_library','measure_local','build_brand','build_brand_final'],
 'I OWUI plugins': ['write_file_tool','see_image_filter'],
}
seen = set()
for g, ms in G.items():
    lines = sum(inv[m]['lines'] for m in ms); seen |= set(ms)
    print(f"{g:20} modules={len(ms):2} lines={lines:5}")
print('unassigned', sorted(set(inv)-seen))
print('total', sum(v['lines'] for v in inv.values()))
# test files: map by imports
tests = glob.glob(root + '/tests/test_*.py')
mod_tests = {}
for t in tests:
    src = open(t).read(); n = len(re.findall(r'^\s+(?:async )?def test', src, re.M))
    imps = set(re.findall(r'^\s*import (\w+)', src, re.M)) | set(re.findall(r'^\s*from (\w+) import', src, re.M))
    imps |= set(m for m in inv if re.search(r"['\"]" + m.replace('_','[-_]') + r"\.py['\"]", src))
    for m in imps & set(inv):
        mod_tests.setdefault(m, []).append((os.path.basename(t), n))
for g, ms in G.items():
    files = {}
    for m in ms:
        for f, n in mod_tests.get(m, []): files[f] = n
    print(g, 'test files', len(files), 'test defs', sum(files.values()))
json.dump({m: v for m, v in mod_tests.items()}, open(sys.argv[3], 'w'), indent=1)
