"""Read-only, bounded data projection of ordinary Python tracebacks.

This does not determine check success, execute source, or interpret exception
text as instructions. The caller retains raw output and uses its existing
excerpts when ``fallback`` is true. Exception groups and non-traceback compiler
output deliberately remain on that path.
"""
import hashlib
import json
from pathlib import PurePosixPath
import re

PYTHON_DIAGNOSTIC_BYTES = 768
MAX_PARSE_BYTES = 262144
_TRACEBACK = 'Traceback (most recent call last):'
_FRAME = re.compile(r'^  File "(.+)", line ([1-9][0-9]*)(?:, in .+)?$')
_EXCEPTION = re.compile(r'^(?:[A-Za-z_][A-Za-z_0-9]*\.)*[A-Z][A-Za-z_0-9]*(?::.*)?$')
_TEST = re.compile(r'^(?:ERROR|FAIL): (.+)$')
_BOUNDARY = re.compile(r'^(?:[=-]{3,}|Ran [0-9]+ tests?\b.*|FAILED \(.*\)|OK)$')


def _size(value):
    # Also fits callers using default json.dumps separators.
    return len(json.dumps(value, ensure_ascii=False).encode('utf-8'))


def _location(path, line, workspace_root):
    if workspace_root is not None:
        root = str(workspace_root).rstrip('/') + '/'
        if path.startswith(root):
            path = path[len(root):]
    value = PurePosixPath(path)
    if (value.is_absolute() or not value.parts or '..' in value.parts
            or path.startswith('<') or '\\' in path or any(ord(c) < 32 for c in path)):
        return None
    return value.as_posix() + ':' + line


def _parse(stderr, workspace_root):
    """Yield each ordinary traceback cause; reject ambiguous tail formatting."""
    lines = stderr.splitlines()
    test, errors, malformed = None, [], False
    index = 0
    while index < len(lines):
        label = _TEST.fullmatch(lines[index])
        if label:
            test = label.group(1)
        if lines[index] != _TRACEBACK:
            index += 1
            continue
        index += 1
        frames, location = 0, None
        while index < len(lines):
            line = lines[index]
            frame = _FRAME.fullmatch(line)
            if frame:
                frames += 1
                candidate = _location(frame.group(1), frame.group(2), workspace_root)
                if candidate is not None:
                    location = candidate
            elif line.startswith('    ') and frames:
                pass  # Source/caret display is data, not another cause.
            else:
                break
            index += 1
        if (index >= len(lines) or not frames or _BOUNDARY.fullmatch(lines[index])
                or not _EXCEPTION.fullmatch(lines[index])):
            malformed = True
            continue
        error = {'exception': lines[index]}
        if location is not None:
            error['location'] = location
        errors.append((error, test))
        index += 1
        # Multi-line messages/notes are not silently shortened into a cause.
        if index < len(lines) and lines[index] and not _BOUNDARY.fullmatch(lines[index]):
            malformed = True
        test = None
    return errors, malformed


def python_traceback_summary(stderr, workspace_root=None, max_bytes=PYTHON_DIAGNOSTIC_BYTES):
    """Return a JSON-safe projection within max_bytes; never mutate stderr.

    ``parsed`` counts ordinary traceback blocks, ``unique`` distinct exact
    exception texts. Grouped causes keep every distinct last workspace location.
    Labels are optional and explicitly counted when omitted. Duplicate causes
    retain their distinct test labels.
    ``fallback`` means raw excerpts are still required (unknown/malformed
    format, oversized input or no cause fits); it is never a success verdict.
    """
    if type(max_bytes) is not int or max_bytes < 512:
        raise ValueError('invalid_diagnostic_limit')
    if not isinstance(stderr, str):
        raise ValueError('invalid_python_diagnostic_output')
    try:
        raw = stderr.encode('utf-8')
    except UnicodeError:
        raise ValueError('invalid_python_diagnostic_output') from None
    summary = {'fallback': True, 'raw_bytes': len(raw),
               'raw_sha256': hashlib.sha256(raw).hexdigest(), 'parsed': 0,
               'unique': 0, 'duplicates': 0, 'omitted': 0,
               'omitted_test_labels': 0, 'max_bytes': max_bytes, 'errors': []}
    if len(raw) > MAX_PARSE_BYTES:
        summary['reason'] = 'input_too_large'
        return summary
    errors, malformed = _parse(stderr, workspace_root)
    unique = {}
    for error, test in errors:
        key = error['exception']
        record = unique.setdefault(key, {'error': {'exception': key, 'locations': []}, 'tests': []})
        location = error.get('location')
        if location is not None and location not in record['error']['locations']:
            record['error']['locations'].append(location)
        if test is not None and test not in record['tests']:
            record['tests'].append(test)
    summary.update(parsed=len(errors), unique=len(unique),
                   duplicates=len(errors) - len(unique), omitted=len(unique),
                   omitted_test_labels=sum(len(row['tests']) for row in unique.values()))
    summary['reason'] = 'malformed_traceback' if malformed else 'unrecognized_output' if not errors else 'tracebacks'
    summary['fallback'] = malformed or not errors
    records = []
    for record in unique.values():
        summary['errors'].append({**record['error'], 'locations': list(record['error']['locations'])})
        summary['omitted'] -= 1
        if _size(summary) > max_bytes:
            summary['errors'].pop()
            summary['omitted'] += 1
            # Preserve cause order; never replace an earlier oversized cause.
            break
        records.append(record)
    if errors and not summary['errors']:
        summary['fallback'] = True
        summary['reason'] = 'causes_too_large'
    for retained, record in zip(summary['errors'], records):
        for label in record['tests']:
            retained.setdefault('tests', []).append(label)
            summary['omitted_test_labels'] -= 1
            if _size(summary) > max_bytes:
                retained['tests'].pop()
                summary['omitted_test_labels'] += 1
                if not retained['tests']:
                    del retained['tests']
                break
    return summary
