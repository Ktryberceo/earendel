"""Keep the outgoing prompt inside the chat window.

The saved chat is not modified. Open WebUI's own summary is off: on this Mac
it spent half a minute rereading filler before the answer. This filter keeps
the current question, short earlier turns, and the lines that carry a code,
a number, a link, or a constraint. The count is one token per three
characters, an overestimate, not the model tokenizer. Ollama on this Mac
does not expose a tokenize endpoint.
"""

import re

CHAT_NUM_CTX = 32768
REPLY_RESERVE = 4096
PROMPT_BUDGET = CHAT_NUM_CTX - REPLY_RESERVE
# Short chats pass through. Distilling starts only when prefill, not the
# answer, would dominate.
WORKING = 6000
NOTE = (
    "La parte iniziale di questo messaggio è stata accorciata. "
    "L'originale resta nella chat.\n\n"
)
CODE = re.compile(r"\b[A-Z]{2,}-\d+\b")
NUMBER = re.compile(r"\b\d{2,}\b")
URL = re.compile(r"https?://\S+")
CONSTRAINT = re.compile(
    r"non scrivere|decisione|vincolo|preferisco|si chiama|fonte|https?://",
    re.IGNORECASE,
)


class Filter:
    async def inlet(self, body: dict, __user__=None, __metadata__=None, __chat_id__=None, __message_id__=None) -> dict:
        messages = body.get("messages")
        if not isinstance(messages, list) or not messages:
            return body
        fitted, action = fit_messages(messages)
        if action != "ok":
            body["messages"] = fitted
            meta = __metadata__ if isinstance(__metadata__, dict) else {}
            chat_id = __chat_id__ or meta.get("chat_id") or body.get("chat_id") or "-"
            message_id = __message_id__ or meta.get("message_id") or "-"
            print(
                f"earendel-budget id={chat_id}:{message_id} action={action} "
                f"before={estimate_messages(messages)} after={estimate_messages(fitted)} "
                f"budget={PROMPT_BUDGET}",
                flush=True,
            )
        return body


def estimate_text(value) -> int:
    if value is None:
        return 0
    if not isinstance(value, str):
        value = str(value)
    if not value:
        return 0
    return max(1, (len(value) + 2) // 3)


def estimate_messages(messages: list) -> int:
    total = 0
    for message in messages:
        if not isinstance(message, dict):
            total += estimate_text(message)
            continue
        total += 4
        content = message.get("content")
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") in ("image", "image_url", "input_image"):
                    total += 1000
                elif isinstance(item, dict):
                    total += estimate_text(item.get("text") or item.get("content") or "")
                else:
                    total += estimate_text(item)
        else:
            total += estimate_text(content)
        if message.get("role") == "tool":
            total += estimate_text(message.get("name"))
    return total


def text_of(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        return "\n".join(part for part in parts if part)
    return str(content or "")


def pieces_of(text: str) -> list:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [part.strip() for part in parts if part.strip()]


def salient(text: str) -> bool:
    return bool(CODE.search(text) or NUMBER.search(text) or URL.search(text) or CONSTRAINT.search(text))


def clip(text: str, limit: int = 240) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def distill(message: dict) -> dict | None:
    """A copy that keeps a short turn whole and a long turn's useful lines."""
    if not isinstance(message, dict):
        return None
    if message.get("role") == "system":
        return dict(message)
    text = text_of(message)
    if message.get("role") == "tool":
        clone = dict(message)
        clone["content"] = text[:800]
        return clone
    if estimate_text(text) <= 150:
        return dict(message)
    parts = pieces_of(text)
    if not parts:
        return None
    chosen = [clip(parts[0])]
    if len(parts) > 1:
        last = clip(parts[-1])
        if last not in chosen:
            chosen.append(last)
    for part in parts:
        if not salient(part):
            continue
        line = clip(part)
        if line not in chosen:
            chosen.append(line)
        if len(chosen) >= 6:
            break
    clone = dict(message)
    clone["content"] = "\n".join(chosen)
    if isinstance(message.get("content"), list):
        clone["content"] = "\n".join(chosen)
    return clone


def shorten_tail(message: dict, used: int) -> dict:
    """Keep the end of an oversized question. The question is usually there."""
    room = PROMPT_BUDGET - used - estimate_text(NOTE) - 4
    if room < 200:
        room = 200
    text = text_of(message)
    keep = text[-(room * 3) :]
    clone = dict(message)
    clone["content"] = NOTE + keep
    return clone


def fit_messages(messages: list) -> tuple:
    """Return a request-sized copy. The input list and its dicts stay intact."""
    if estimate_messages(messages) <= WORKING:
        return messages, "ok"
    system = [item for item in messages if isinstance(item, dict) and item.get("role") == "system"]
    rest = [item for item in messages if not (isinstance(item, dict) and item.get("role") == "system")]
    if not rest:
        return messages, "ok"
    question = rest[-1]
    older = [item for item in (distill(message) for message in rest[:-1]) if item]
    fitted = system + older + [question if isinstance(question, dict) else question]
    action = "estratto"
    while len(fitted) > len(system) + 1 and estimate_messages(fitted) > PROMPT_BUDGET:
        fitted = system + fitted[len(system) + 1 :]
        action = "taglio"
    if estimate_messages(fitted) > PROMPT_BUDGET and isinstance(question, dict):
        fitted = system + [shorten_tail(question, estimate_messages(system))]
        action = "accorciato"
    return fitted, action


def _check():
    small = [
        {"role": "system", "content": "istruzioni"},
        {"role": "user", "content": "ciao"},
        {"role": "assistant", "content": "pronto"},
    ]
    assert fit_messages(small)[1] == "ok"

    older = "DECISO NORD-17. Non scrivere BANANA. " + ("vecchio " * 20000)
    newer = "Qual era il codice? Rispondi soltanto con quel codice."
    long = [
        {"role": "system", "content": "istruzioni attive"},
        {"role": "user", "content": older},
        {"role": "assistant", "content": "ok " * 20000},
        {"role": "user", "content": newer},
    ]
    fitted, action = fit_messages(long)
    assert action == "estratto"
    blob = "\n".join(text_of(item) if isinstance(item, dict) else str(item) for item in fitted)
    assert "NORD-17" in blob
    assert fitted[-1]["content"] == newer
    assert long[1]["content"] == older

    huge = [{"role": "user", "content": "INIZIO " + ("x" * 200000) + " FINE"}]
    shortened, action = fit_messages(huge)
    assert action == "accorciato"
    assert shortened[0]["content"].startswith("La parte iniziale")
    assert shortened[0]["content"].endswith("FINE")
    assert estimate_messages(shortened) <= PROMPT_BUDGET
    assert huge[0]["content"].startswith("INIZIO")
    print("ok")


if __name__ == "__main__":
    _check()
