"""The composer's "@" picker writes "@path" for a file of the chat's project. The reading, the chat note
and the job inputs are tested in host/crates/host/src/at_references.rs; this checks that the host's
turn uses them: a client copy of the references is discarded, they are read after the delivered
project is known and before routing, applied after it, and a project job copies them as inputs.
No model, no network."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AtReferencesWiring(unittest.TestCase):
    def test_the_turn_reads_them_from_the_delivered_project(self):
        source = (ROOT / 'host/crates/host/src/task_loop/completion.rs').read_text()
        def body(name):
            start = source.index(f'async fn {name}(')
            return source[start:source.index('\n}\n', start)]

        self.assertIn('route_entry_for_destination(host, raw, headers, trace, false, None, false).await', body('route_entry'))
        self.assertIn('route_entry_for_destination(host, &raw, headers, Some(trace), grant.is_some(), approved_model, local_handover_only).await',
                      body('complete_traced'))
        entry = body('route_entry_for_destination')
        dropped = entry.index('m.shift_remove(crate::at_references::KEY);')
        delivered = entry.index('body[crate::chat_agent::DELIVERED_KEY] = delivered;')
        read = entry.index('crate::at_references::resolve(root.as_deref(), &current)')
        routed = entry.index('route_request(&host2, &mut body')
        applied = entry.index('crate::at_references::apply(&mut body, job, &note);')
        self.assertIn('let in_cloud = cloud.is_some();', entry)
        self.assertIn('if in_cloud { crate::at_references::for_cloud_chat(root.as_deref(), found) } else { found }', entry)
        self.assertIn('crate::at_references::chat_note(&shown)', entry)
        self.assertLess(dropped, delivered)
        self.assertLess(delivered, read)
        self.assertLess(read, routed)
        self.assertLess(routed, applied)

    def test_the_picker_and_the_turn_use_one_rule_for_the_project(self):
        completion = (ROOT / 'host/crates/host/src/task_loop/completion.rs').read_text()
        program = completion[completion.index('pub async fn delivered_program'):]
        program = program[:program.index('\n}\n')]
        # Both read the authenticated branch. Only the turn can request its prior inline attachment.
        self.assertIn('branch_delivery(host, chat_id, Some(direct), headers, inline_request, None)', program)
        root = completion[completion.index('pub async fn delivered_root'):]
        root = root[:root.index('\n}\n')]
        self.assertIn('branch_delivery(host, chat_id, direct, headers, None, None)', root)
        files = completion[completion.index('pub async fn chat_files'):]
        files = files[:files.index('\n}\n')]
        self.assertIn('delivered_root(host, &json!(chat_id), None, headers)', files)
        self.assertIn('crate::at_references::list_files(&root)', files)
        handle = (ROOT / 'host/crates/host/src/task_loop/handle.rs').read_text()
        self.assertIn('("GET", "/earendel/chat-files") => self.chat_files().await', handle)
        route = handle[handle.index('async fn chat_files(self)'):]
        route = route[:route.index('super::completion::chat_files(')]
        self.assertIn('crate::capabilities::refusal(&request)', route)  # the native app only, as Capacità
        self.assertIn('authenticated(host, &headers)', route)
        self.assertIn('window_ok(&chat)', route)

    def test_a_project_job_copies_them_as_inputs(self):
        runtime = (ROOT / 'host/crates/host/src/developer_runtime.rs').read_text()
        add = runtime[runtime.index('pub fn add_attachments'):]
        add = add[:add.index('\n    }\n')]
        self.assertIn('crate::at_references::job_inputs(body.get(crate::at_references::KEY).unwrap_or(&Value::Null))', add)

    def test_the_host_reads_documents_through_the_documents_crate(self):
        cargo = (ROOT / 'host/crates/host/Cargo.toml').read_text()
        self.assertIn('earendel-documents = { path = "../documents" }', cargo)
        lock = (ROOT / 'host/Cargo.lock').read_text()
        host = lock[lock.index('name = "earendel-host"'):]
        self.assertIn('"earendel-documents"', host[:host.index('[[package]]')])


if __name__ == '__main__':
    unittest.main()
