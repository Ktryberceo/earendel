"""Restore a missing Open WebUI reply only when its recorded user still owns the active branch."""
import hashlib
import json
import time


def _lost_user(messages, history, parent_id, reply_id, form, user_row):
    """The person's message, back from its own normalized record, when the chat's JSON lost it.

    Live test 2026-11-30, item 8 redo (defect 13): the job's admission saved the follow-up and its reply
    («Preparing the local project.»); a status event's whole-chat write from an older read then put the
    chat's JSON back without both (`chat.updated_at` stayed at the admission second, the `chat_message`
    rows kept the two), and at delivery this restore refused for the missing parent: neither the request
    nor the answer showed. The message comes back only as recorded (id, role, parent, bound sha256) and
    only where the branch it belongs to still ends: the cursor on its parent, which has no other child."""
    if not isinstance(user_row, dict) or parent_id in messages:
        return None
    grandparent_id = form.get('user_parent_id')
    content = user_row.get('content')
    if (user_row.get('id') != parent_id or user_row.get('role') != 'user'
            or user_row.get('parentId') != grandparent_id or not isinstance(content, str)
            or hashlib.sha256(content.encode()).hexdigest() != form.get('user_message_sha256')
            or history.get('currentId') != grandparent_id or reply_id in messages):
        return None
    if grandparent_id is not None:
        grandparent = messages.get(grandparent_id)
        if not isinstance(grandparent, dict) or (grandparent.get('childrenIds') or []) not in ([], [parent_id]):
            return None
    return {**user_row, 'childrenIds': [reply_id]}


def _project_status(content, form):
    """Only an empty bubble, the admission placeholder or this job's recorded live text."""
    return isinstance(content, str) and (not content or content == form.get('placeholder')
            or hashlib.sha256(content.encode()).hexdigest() == form.get('last_live_sha256'))


def repaired_chat(stored, reply_id, form, user_row=None):
    history = stored.get('history') or {}
    messages = history.get('messages') or {}
    parent_id = form.get('user_message_id')
    if not isinstance(parent_id, str) or not parent_id or not reply_id or parent_id == reply_id:
        return None
    lost = _lost_user(messages, history, parent_id, reply_id, form, user_row)
    if lost is not None:
        messages = {**messages, parent_id: lost}
        grandparent_id = form.get('user_parent_id')
        if grandparent_id is not None:
            messages[grandparent_id] = {**messages[grandparent_id], 'childrenIds': [parent_id]}
        history = {**history, 'currentId': parent_id}
    parent = messages.get(parent_id)
    reply = form.get('reply')
    if not isinstance(reply, dict) or not isinstance(parent, dict):
        return None
    if reply_id in messages:
        pending = messages[reply_id]
        if (not isinstance(pending, dict) or form.get('closing_project') is not True or 'unfinished_content' not in form
                or (pending.get('done') is not False and not _project_status(pending.get('content'), form))
                or pending.get('role') != 'assistant'
                or pending.get('id') != reply_id or pending.get('parentId') != parent_id
                or pending.get('childrenIds') != []
                or any(f not in (reply.get('files') or []) for f in (pending.get('files') or []))
                or pending.get('content') not in (form['unfinished_content'], form.get('placeholder'))):
            return None
    if (history.get('currentId') not in (parent_id, reply_id)
            or parent.get('id') != parent_id or parent.get('role') != 'user'
            or parent.get('parentId') != form.get('user_parent_id') or parent.get('childrenIds') != [reply_id]
            or not isinstance(parent.get('content'), str)
            or hashlib.sha256(parent['content'].encode()).hexdigest() != form.get('user_message_sha256')
            or reply.get('id') != reply_id or reply.get('parentId') != parent_id
            or reply.get('role') != 'assistant' or reply.get('done') is not True or reply.get('childrenIds') != []):
        return None
    return {**stored, 'history': {**history, 'messages': {**messages, reply_id: reply}, 'currentId': reply_id}}


def _user_row(row, chat_id, user_id, message_id):
    """A normalized `chat_message` row of the person's message as a history entry, or None."""
    if row is None or row.chat_id != chat_id or row.user_id != user_id or row.role != 'user':
        return None
    entry = {'id': message_id, 'parentId': row.parent_id, 'role': 'user', 'content': row.content,
             'timestamp': row.created_at}
    if row.files:
        entry['files'] = row.files
    if row.model_id:
        entry['models'] = [row.model_id]
    return entry


def register(router):
    from fastapi import Depends, HTTPException
    from sqlalchemy import Text, cast, select, update
    from open_webui.internal.db import get_async_session
    from open_webui.models.chats import Chat
    from open_webui.models.chat_messages import ChatMessage, ChatMessages
    from open_webui.utils.auth import get_verified_user

    @router.post('/{id}/messages/{message_id}/restore-project-reply', response_model=bool)
    async def restore_project_reply(id: str, message_id: str, form: dict,
                                    user=Depends(get_verified_user), db=Depends(get_async_session)):
        owner = (Chat.id == id, Chat.user_id == user.id)
        # Compare the raw database value, so a writer between our read and update wins.
        raw = cast(Chat.chat, Text)
        original = (await db.execute(select(raw).where(*owner))).scalar_one_or_none()
        if original is None:
            raise HTTPException(404)
        # SQLite ignores SELECT FOR UPDATE. Claim the unchanged chat before reading normalized
        # rows, so another writer cannot complete a row between that read and our commit.
        locked = await db.execute(update(Chat).where(*owner, raw == original).values(
            updated_at=Chat.updated_at).execution_options(synchronize_session=False))
        if locked.rowcount != 1:
            await db.rollback()
            raise HTTPException(409)
        stored = json.loads(original)
        parent_id = form.get('user_message_id')
        user_row = None
        if isinstance(parent_id, str) and parent_id and parent_id not in ((stored.get('history') or {}).get('messages') or {}):
            row = await db.get(ChatMessage, f'{id}-{parent_id}')
            user_row = _user_row(row, id, user.id, parent_id)
        key = f'{id}-{message_id}'
        row = await db.get(ChatMessage, key, populate_existing=True, with_for_update=True)
        # A stale whole-chat save can land after a completed reply was normalized. On reopen
        # restore that exact result (including attachments); do not synthesize another ending.
        owned = (row is not None and row.role == 'assistant' and row.user_id == user.id
                 and row.chat_id == id and row.parent_id == parent_id)
        closing = form.get('closing_project') is True
        reopening = owned and closing and form.get('reopening') is True and isinstance(form.get('reply'), dict)
        status = owned and closing and _project_status(row.content, form)
        recorded = reopening and row.done and not status
        if recorded:
            reply = {**form['reply'], 'content': row.content, 'output': row.output or [],
                     'files': row.files or [], 'model': row.model_id, 'timestamp': row.created_at,
                     'error': row.error}
            for field in ['sources', 'embeds', 'meta', 'usage']:
                value = getattr(row, field)
                if value is not None:
                    reply[field] = value
            form = {**form, 'reply': reply}
        elif reopening and row.files:
            files = list(row.files)
            files.extend(f for f in (form['reply'].get('files') or []) if f not in files)
            form = {**form, 'reply': {**form['reply'], 'files': files}}
        merged = repaired_chat(stored, message_id, form, user_row)
        if merged is None:
            raise HTTPException(409)
        now = int(time.time())
        await db.execute(update(Chat).where(*owner).values(
            chat=merged, current_message_id=message_id, updated_at=now).execution_options(synchronize_session=False))

        # Keep the normalized history and the visible chat in the same transaction.
        # A completed or differently bound normalized reply wins, even when the JSON lost it.
        reply = form['reply']
        if row is None:
            db.add(ChatMessages._build_message(key, id, user.id, reply, now))
        elif (owned and (not row.done or status)
              and (row.content == form.get('placeholder')
                   or (closing and ('unfinished_content' not in form or row.content == form['unfinished_content'])))
              and (not row.files or (closing and all(f in (reply.get('files') or []) for f in row.files)))
              and (not row.output or closing)):
            ChatMessages._apply_message_data(row, reply, now)
        elif not recorded:
            await db.rollback()
            raise HTTPException(409)
        await db.commit()
        return True
