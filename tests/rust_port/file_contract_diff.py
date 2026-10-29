"""Differential test of file_contract (Python) against its Rust port, on the regex corpus.

Each text of regex_diff.corpus() runs as a current message, a follow-up after earlier turns, a TXT
export block and a tool output. Usage: python3 tests/rust_port/file_contract_diff.py [--limit N]
"""
import argparse
import json
import sys

from frontend_prototype_diff import corpus, report, run_cases



def cases(texts):
    import file_contract as fc
    for text in texts:
        export = 'Crea un file TXT chiamato nota.txt con questo testo esatto:\n```text\n' + text + '\n```'
        history = [{'role': 'user', 'content': 'Prepara un report in formato csv'},
                   {'role': 'assistant', 'content': 'Ecco il json richiesto.'}]
        bodies = [{'messages': [{'role': 'user', 'content': text}]},
                  {'messages': [*history, {'role': 'user', 'content': text}]},
                  {'messages': [*history, {'role': 'user', 'content': text + ' salvalo'}]},
                  {'user_message': {'content': [{'text': text}, {'text': 3}]}},
                  {'messages': [{'role': 'user', 'content': export}]}]
        for body in bodies:
            yield 'current_text', fc.current_text, {'body': body}
            yield 'text_export', fc.text_export, {'body': body}
            yield 'requested_file', fc.requested_file, {'body': body, 'use_routes': True, '_routes': {}}
            yield 'requested_file', fc.requested_file, {'body': body, 'use_routes': False, '_routes': {}}
            yield '_keyword_suffix', fc._keyword_suffix, {'body': body}
            yield '_keyword_file', fc._keyword_file, {'body': body, 'require_action': True}
            yield '_keyword_file', fc._keyword_file, {'body': body, 'require_action': False}
        yield '_file_text', fc._file_text, {'value': [{'text': text}, {'text': 1.5}, {'text': [text]}, {}]}
        contract = fc.text_export({'messages': [{'role': 'user', 'content': export}]})
        yield 'file_instruction', fc.file_instruction, {'contract': {'suffix': text}}
        yield 'skill_input_error', fc.skill_input_error, {'contract': contract}
        yield 'skill_unavailable', fc.skill_unavailable, {'contract': contract}
        yield 'skill_payload_matches', fc.skill_payload_matches, {'payload': text.encode('utf-8', 'surrogatepass'), 'contract': contract}
        receipt = json.dumps({'ok': True, 'operation': 'write_file', 'file': {'id': text}, 'sha256': 'x', 'skill_error': text})
        message = {'output': [{'type': 'function_call', 'name': 'write_file', 'call_id': 'c'},
                              {'type': 'function_call_output', 'call_id': 'c', 'status': 'completed', 'output': receipt},
                              {'type': 'function_call_output', 'call_id': 'c', 'status': 'completed', 'output': text},
                              {'type': 'function_call_output', 'output': [{'text': text}]}]}
        yield 'receipts', fc.receipts, {'message': message}
        yield 'skill_tool_error', fc.skill_tool_error, {'message': message}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()
    import file_contract
    # Python's requested_file has no _routes parameter: its route memo is developer_intent._ROUTES ({}).
    original = file_contract.requested_file
    file_contract.requested_file = lambda body, use_routes, _routes: original(body, use_routes)
    try:
        return report(*run_cases('file_contract', cases(corpus(args.limit))))
    finally:
        file_contract.requested_file = original


if __name__ == '__main__':
    sys.exit(main())
