"""Isolated developer.project campaign using the actual existing local model.

Explicit invocation only; no services are started or altered. This is backend
evidence, never proof of graphical interaction or save-to-Desktop.
"""
import argparse
import asyncio
import hashlib
import json
import os
import signal
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from developer_intent import developer_request
from developer_jobs import DeveloperJob, generate_plan, generate_review
from developer_workspace import Workspace
from developer_tools import ToolLoopJob, chat_turn, TOOLS
from developer_agents import ExternalAgentJob
from developer_review_v2 import with_review_v2

CASES = {
    'S01': 'crea un progetto rust: un programma che stampa la somma di 2 e 3, con un test unitario della funzione somma',
    'U01': 'costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop',
    'U02': '*\n* costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop\n*',
    'U03': ('allora mi servirebbe un piccolo software in rust che puoi mettere sul desktop che costruisca '
            'un piccola rete neurale per calcolare in tempo reale quanti colori ci sono sullo schermo e lo '
            'mostri in un contatore semplice RGB'),
    # Founder-approved revision of U03 in which the neural network has a real role.
    'U04': ('Costruisci un piccolo software in Rust da mettere sul desktop che mostri in tempo reale quanti colori distinti percepisce una persona guardando lo schermo, con un contatore RGB.\n'
            '\n'
            'Perché serve una rete neurale: contare i valori RGB esatti non ha senso, perché antialiasing e sfumature creano migliaia di varianti quasi identiche. Usa invece una piccola rete neurale competitiva (mappa di Kohonen a 16 neuroni): ogni neurone ha un peso RGB, impara un colore prototipo dai pixel campionati e continua ad aggiornarsi mentre lo schermo cambia.\n'
            '\n'
            'Requisiti:\n'
            '1. Campiona lo schermo circa due volte al secondo a bassa risoluzione, senza bloccare la finestra.\n'
            '2. A ogni campione allena la rete: per ogni pixel trova il neurone vincente (distanza RGB minima) e avvicina il suo peso e quello dei due vicini, con un tasso di apprendimento che decresce nel tempo fino a un minimo.\n'
            "3. Un colore percepito è un neurone che vince almeno il 3% dei pixel dell'ultimo campione; unisci i neuroni i cui pesi distano meno di 24 in RGB.\n"
            '4. Nella finestra mostra il numero di colori percepiti e, per ciascuno, un quadratino del suo colore con valori R, G, B e percentuale, ordinati dal più frequente.\n'
            '5. Tasto R: azzera la rete e ricomincia a imparare.\n'
            '6. Test unitari con pixel sintetici: due colori puri danno 2 colori percepiti; tre colori con piccolo rumore attorno danno 3; dopo il reset i pesi tornano iniziali.'),
    # Second complex case of a different runtime, to check the loop generalizes.
    'U05': ('Scrivi un progetto Python, solo libreria standard, con una piccola rete neurale multistrato implementata a mano: 2 ingressi, uno strato nascosto di 8 neuroni con tanh e 1 uscita sigmoide, addestrata con discesa del gradiente e backpropagation.\n'
            '\n'
            "Dati: punti generati nel quadrato da -1 a 1, etichetta 1 se il punto sta dentro il cerchio di raggio 0,6 centrato nell'origine, altrimenti 0. Usa un seme casuale fisso.\n"
            '\n'
            'Requisiti:\n'
            '1. Genera 400 punti di addestramento e 200 di verifica.\n'
            '2. Addestra per epoche con tasso di apprendimento configurabile; registra la perdita (entropia incrociata media) di ogni epoca.\n'
            '3. Una funzione predict che restituisce la probabilità per un punto.\n'
            "4. Uno script da terminale che addestra, stampa la perdita ogni 100 epoche e alla fine l'accuratezza sul set di verifica.\n"
            "5. Test unittest: il gradiente della backpropagation coincide con quello numerico per differenze finite (tolleranza 1e-5); dopo l'addestramento l'accuratezza sul set di verifica è almeno 90%; la perdita finale è minore di quella iniziale."),
}


def record_generation_failure(directory, attempt, error, *, prefix='invalid-'):
    """Retain only transport/validator metadata; logging cannot replace its error."""
    metrics = getattr(error, 'metrics', {})
    detail = getattr(error, 'plan_error', None)
    value = {'attempt': attempt, 'exception_type': type(error).__name__,
        'metrics': {key: metrics[key] for key in (
            'firstcontent_ms', 'lastcontent_ms', 'outputbytes', 'thinkingbytes',
            'thinking_sha256', 'elapsed_ms', 'load_duration', 'prompt_eval_duration',
            'eval_duration', 'prompt_eval_count', 'eval_count', 'total_duration')
            if isinstance(metrics, dict) and key in metrics}}
    if isinstance(detail, dict):
        value['plan_error'] = {key: detail[key] for key in ('field', 'reason', 'allowed', 'limits') if key in detail}
    try:
        payload = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8')
        target = directory / (prefix + str(attempt) + '.json')
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'wb') as output:
            output.write(payload)
    except (OSError, ValueError, TypeError):
        # Disk/serialization failures must preserve the original generation error.
        pass


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', choices=CASES, required=True)
    parser.add_argument('--model', choices=('qwen3.5:9b', 'qwen3.8:27b', 'qwen3.5:9b-q4_K_M', 'qwen3.8:27b-q4_K_M', 'qwen3.6:35b-coding'), required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--model-default-thinking', action='store_true',
                        help='Explicit single-variable calibration; production default remains unchanged.')
    parser.add_argument('--actor', choices=('plan', 'tools', 'codex', 'opencode', 'goose'), default='plan',
                        help='Explicit opt-in: tools runs the prototype tool-call actor (developer_tools.py); '
                             'codex/opencode/goose run that external agent (developer_agents.py).')
    parser.add_argument('--agent-binary', type=Path, help='Pinned external agent executable.')
    parser.add_argument('--review', choices=('v1', 'v2'), default='v1',
                        help='Explicit opt-in: v2 uses the requirement-tracing reviewer (developer_review_v2.py).')
    parser.add_argument('--review-model', choices=('qwen3.6:35b-coding', 'qwen3.8:27b-q4_K_M'),
                        help='v2 only: local model for the review step (default: the job model).')
    parser.add_argument('--review-thinking', choices=('on', 'off'), default='on', help='v2 only.')
    parser.add_argument('--resume-from', type=Path,
                        help='Copy sources and actual feedback from a failed owned campaign; no success is inherited.')
    args = parser.parse_args()
    if args.actor != 'plan' and (args.resume_from or args.model_default_thinking):
        raise SystemExit('The tool-loop and agent prototypes have no resume or thinking calibration.')
    agent = args.actor in ('codex', 'opencode', 'goose')
    if agent and not (args.agent_binary and args.agent_binary.is_file()):
        raise SystemExit('External agents need --agent-binary.')
    if args.output.exists():
        raise SystemExit('Use a new output directory; previous attempts are preserved.')
    args.output.mkdir(parents=True, mode=0o700)
    manifest = {name: hashlib.sha256((ROOT / 'scripts' / name).read_bytes()).hexdigest()
        for name in ('developer_intent.py', 'developer_brief.py', 'developer_jobs.py', 'developer_data.py', 'developer_workspace.py', 'developer_context.py', 'developer_python_diagnostics.py', 'developer_review.py',
                     'developer-support/earendel_macos.rs')
        + (('developer_tools.py',) if args.actor != 'plan' else ())
        + (('developer_agents.py',) if args.actor in ('codex', 'opencode', 'goose') else ())
        + (('developer_review_v2.py',) if args.review == 'v2' else ())}
    snapshot = args.output / 'source-snapshot'
    snapshot.mkdir(mode=0o700)
    for name in manifest:
        (snapshot / name).parent.mkdir(parents=True, exist_ok=True)
        (snapshot / name).write_bytes((ROOT / 'scripts' / name).read_bytes())
    (snapshot / 'developer_evaluation.py').write_bytes(Path(__file__).read_bytes())
    workspace = Workspace(args.output / 'project')
    admission = await workspace.admission()
    if not admission['ok']:
        raise SystemExit('Sandbox admission failed; no inference started.')
    request = {'user_message': CASES[args.case]}
    contract = developer_request(request)
    prepared_support, resumed = None, None
    initial_feedback = []
    if args.resume_from:
        # Explicit test-driver continuation, never a production/caller permission.
        previous = args.resume_from.resolve()
        campaign_root = (ROOT / 'output/ear-102/developer-loop').resolve()
        if previous.parent != campaign_root or args.resume_from.is_symlink():
            raise SystemExit('Only a retained owned developer campaign can be resumed.')
        retained = json.loads((previous / 'evidence.json').read_text())
        if (retained['case'] != args.case or retained['model'] != args.model
                or retained['request_sha256'] != contract['request_sha256']
                or retained['result']['ok']):
            raise SystemExit('Continuation case/model/request/failure does not match.')
        original_support = (previous / 'source-snapshot/developer-support/earendel_macos.rs').read_bytes()
        if hashlib.sha256(original_support).hexdigest() != manifest['developer-support/earendel_macos.rs']:
            raise SystemExit('Prepared support version changed; preserve the previous sources.')
        seed = original_support.split(b'#[cfg(test)]\nmod tests {', 1)[0]
        prepared_support = {'path': 'earendel_macos.rs',
                            'source_sha256': hashlib.sha256(original_support).hexdigest(),
                            'workspace_sha256': hashlib.sha256(seed).hexdigest()}
        prior_workspace = Workspace(previous / 'project')
        rows = prior_workspace.list_files()
        for row in rows:
            content = prior_workspace.read_file(row['path'])
            if hashlib.sha256(content.encode()).hexdigest() != row['sha256']:
                raise SystemExit('Retained source changed during the copy.')
            workspace.write_file(row['path'], content)
        checks = [h for h in retained['result']['history'] if h['phase'] == 'check']
        if checks:
            final_step = checks[-1]['step']
            initial_feedback = [h for h in checks if h['step'] == final_step]
            # Preserve the last actual rejection after these checks, too. A
            # continuation must not silently repeat a rejected overlapping plan.
            rejected = next((h for h in reversed(retained['result']['history'])
                if h.get('phase') in ('source', 'plan') and h.get('ok') is False
                and h.get('step', 0) >= final_step), None)
            if rejected:
                initial_feedback.append({key: rejected[key] for key in
                    ('ok', 'reason', 'plan_error') if key in rejected})
        resumed = {'path': str(previous), 'evidence_sha256': hashlib.sha256(
            (previous / 'evidence.json').read_bytes()).hexdigest(), 'sources': rows,
            'native_success_inherited': False, 'artifact_success_inherited': False}
    async def notice(text):
        print(json.dumps({'elapsed_s': round(time.monotonic() - started, 3), 'phase': text}), flush=True)
    counter = 0
    review_counter = 0
    async def generator(model, messages, timeout):
        nonlocal counter
        counter += 1
        before = args.output / ('input-' + str(counter) + '.json')
        before.write_text(json.dumps(messages, ensure_ascii=False, indent=2))
        before.chmod(0o600)
        try:
            plan, metrics = await generate_plan(model, messages, timeout=timeout,
                                               model_default_thinking=args.model_default_thinking)
        except (Exception, asyncio.CancelledError) as error:
            record_generation_failure(args.output, counter, error)
            raise
        after = args.output / ('plan-' + str(counter) + '.json')
        after.write_text(json.dumps({'plan': plan, 'metrics': metrics}, ensure_ascii=False, indent=2))
        after.chmod(0o600)
        return plan, metrics
    async def reviewer(model, messages, timeout):
        nonlocal review_counter
        review_counter += 1
        before = args.output / ('review-input-' + str(review_counter) + '.json')
        before.write_text(json.dumps(messages, ensure_ascii=False, indent=2))
        before.chmod(0o600)
        try:
            plan, metrics = await generate_review(model, messages, timeout=timeout)
        except (Exception, asyncio.CancelledError) as error:
            record_generation_failure(args.output, review_counter, error, prefix='invalid-review-')
            raise
        after = args.output / ('review-' + str(review_counter) + '.json')
        after.write_text(json.dumps({'plan': plan, 'metrics': metrics}, ensure_ascii=False, indent=2))
        after.chmod(0o600)
        return plan, metrics
    turn_counter = 0
    async def chat(model, messages, tools, timeout):
        nonlocal turn_counter
        turn_counter += 1
        try:
            reply, metrics = await chat_turn(model, messages, tools, timeout=timeout)
        except (Exception, asyncio.CancelledError) as error:
            record_generation_failure(args.output, turn_counter, error, prefix='invalid-turn-')
            raise
        after = args.output / ('turn-' + str(turn_counter) + '.json')
        after.write_text(json.dumps({'messages_sent': len(messages),
            'context_bytes': len(json.dumps(messages, ensure_ascii=False).encode()),
            'reply': reply, 'metrics': metrics}, ensure_ascii=False, indent=2))
        after.chmod(0o600)
        return reply, metrics
    started = time.monotonic()
    review_class = ((lambda cls: with_review_v2(cls, model=args.review_model,
                                                thinking=args.review_thinking == 'on'))
                    if args.review == 'v2' else (lambda cls: cls))
    if agent:
        job = review_class(ExternalAgentJob)(workspace, contract, args.model, args.actor, args.agent_binary,
                               args.output / 'agent-work', args.output / 'agent-home', notify=notice,
                               reviewer=reviewer, log_dir=args.output)
    elif args.actor == 'tools':
        job = review_class(ToolLoopJob)(workspace, contract, args.model, chat=chat, notify=notice,
                          reviewer=reviewer)
    else:
        job = review_class(DeveloperJob)(workspace, contract, args.model, notify=notice, generator=generator,
                                         prepared_support=prepared_support, reviewer=reviewer)
    job.feedback = initial_feedback
    task = asyncio.create_task(job.run())
    event_loop = asyncio.get_running_loop()
    event_loop.add_signal_handler(signal.SIGINT, task.cancel)
    try:
        result = await task
    except asyncio.CancelledError:
        result = {'ok': False, 'reason': 'cancelled', 'history': job.history}
    finally:
        event_loop.remove_signal_handler(signal.SIGINT)
    payload = result.pop('payload', None)
    if args.actor == 'tools':
        transcript = args.output / 'transcript.json'
        transcript.write_text(json.dumps(job.messages, ensure_ascii=False, indent=2))
        transcript.chmod(0o600)
    if payload:
        (args.output / result['name']).write_bytes(payload)
    agent_binary = ({'path': str(args.agent_binary.resolve()), 'sha256': hashlib.sha256(
        args.agent_binary.resolve().read_bytes()).hexdigest()} if agent else None)
    if agent:
        result['agent_passes'] = job.passes
    evidence = {'case': args.case, 'model': args.model, 'actor': args.actor, 'review': args.review,
        'review_model': args.review_model or args.model if args.review == 'v2' else args.model,
        'review_thinking': args.review_thinking if args.review == 'v2' else 'off',
        'agent_binary': agent_binary,
        'request_sha256': contract['request_sha256'],
        'generation_settings': {'think': None if args.model_default_thinking else False,
                                'temperature': 0, 'num_ctx': 32768,
                                **({'num_predict': 8192, 'tools': [t['function']['name'] for t in TOOLS]}
                                   if args.actor == 'tools' else {})},
        'review_settings': {'think': False, 'temperature': 0, 'num_ctx': 32768,
                            'scope': 'separate_read_only_model_static_review',
                            'acceptance_verified': False, 'execution_observed': False},
        'source_modules': manifest, 'resumed_failed_campaign': resumed,
        'admission': admission, 'elapsed_s': round(time.monotonic() - started, 3), 'result': result,
        'native_graphical_proof': False, 'desktop_save_proof': False}
    target = args.output / 'evidence.json'
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2))
    target.chmod(0o600)
    print(json.dumps({'ok': result['ok'], 'reason': result.get('reason'), 'rounds':
        len([h for h in result['history'] if h['phase'] == 'generation']),
        **({key: result.get(key) for key in ('turns', 'finish_attempts', 'tool_counts', 'passes', 'agent_seconds')
            if key in result} if args.actor != 'plan' else {}), 'evidence': str(target)}), flush=True)


if __name__ == '__main__':
    asyncio.run(main())
