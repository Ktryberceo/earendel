"""Restore a missing Open WebUI reply only when its recorded user still owns the active branch."""
import hashlib
import json
import time


def repaired_chat(stored, reply_id, form):
    history = stored.get('history') or {}
    messages = history.get('messages') or {}
    parent_id = form.get('user_message_id')
    if not isinstance(parent_id, str) or not parent_id or not reply_id or parent_id == reply_id:
        return None
    parent = messages.get(parent_id)
    reply = form.get('reply')
    if not isinstance(reply, dict) or not isinstance(parent, dict):
        return None
    if (reply_id in messages or history.get('currentId') not in (parent_id, reply_id)
            or parent.get('id') != parent_id or parent.get('role') != 'user'
            or parent.get('parentId') != form.get('user_parent_id') or parent.get('childrenIds') != [reply_id]
            or not isinstance(parent.get('content'), str)
            or hashlib.sha256(parent['content'].encode()).hexdigest() != form.get('user_message_sha256')
            or reply.get('id') != reply_id or reply.get('parentId') != parent_id
            or reply.get('role') != 'assistant' or reply.get('done') is not True or reply.get('childrenIds') != []):
        return None
    return {**stored, 'history': {**history, 'messages': {**messages, reply_id: reply}, 'currentId': reply_id}}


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
        merged = repaired_chat(json.loads(original), message_id, form)
        if merged is None:
            raise HTTPException(409)
        now = int(time.time())
        changed = await db.execute(update(Chat).where(*owner, raw == original).values(
            chat=merged, current_message_id=message_id, updated_at=now).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            await db.rollback()
            raise HTTPException(409)

        # Keep the normalized history and the visible chat in the same transaction.
        # A completed or differently bound normalized reply wins, even when the JSON lost it.
        key = f'{id}-{message_id}'
        row = await db.get(ChatMessage, key, populate_existing=True, with_for_update=True)
        reply = form['reply']
        if row is None:
            db.add(ChatMessages._build_message(key, id, user.id, reply, now))
        elif (row.chat_id == id and row.user_id == user.id and row.parent_id == reply['parentId']
              and row.role == 'assistant' and not row.done and row.content == form.get('placeholder')
              and not row.files and not row.output):
            ChatMessages._apply_message_data(row, reply, now)
        else:
            await db.rollback()
            raise HTTPException(409)
        await db.commit()
        return True
