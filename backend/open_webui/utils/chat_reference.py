"""Compact summaries for referenced chats.

When a user references another chat (attaching it to a message, or the model
calling view_chat), the model receives a summary of that chat instead of its
full transcript. This keeps a new chat small when it builds on a long one.
Files attached in the referenced chat are listed by name only, so the user can
re-attach the ones that are still needed.

Summaries are cached in the referenced chat's meta, keyed by its current
message id, and regenerated only when that chat has moved on.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import Request
from open_webui.constants import TASKS
from open_webui.models.chats import ChatModel, Chats
from open_webui.utils.misc import get_content_from_message, get_message_list

log = logging.getLogger(__name__)

META_KEY = 'reference_summary'
# Bump to invalidate every cached summary when the prompt or format changes.
SUMMARY_VERSION = 1

# Bounds on the transcript sent to the task model, so very long chats still
# fit its context window. The opening and the most recent part are kept.
MAX_MESSAGE_CHARS = 6000
MAX_TRANSCRIPT_CHARS = 120_000
HEAD_SHARE = 0.3

# Used only if summary generation fails: the tail of the transcript.
FALLBACK_CHARS = 8000

SUMMARY_PROMPT = """You are condensing an earlier conversation so it can be continued in a new chat.
Write a compact summary that lets someone pick up the work without reading the original.

Include, where present:
- The goal or topic of the conversation
- Key facts, requirements and constraints that were established
- Decisions made and conclusions reached
- Important outputs, kept short (quote short code, commands, names or numbers exactly when they matter)
- Open questions and next steps

Rules:
- Be concise: use short bullet points under brief headings, no preamble, no closing remarks.
- Do not invent anything that is not in the conversation.
- Write in the same language as the conversation.

<conversation title="{title}">
{transcript}
</conversation>"""


def _message_list(chat: ChatModel) -> list[dict]:
    history = (chat.chat or {}).get('history', {}) or {}
    return get_message_list(history.get('messages', {}), history.get('currentId'))


def _fingerprint(chat: ChatModel, messages: list[dict]) -> str:
    current_id = ((chat.chat or {}).get('history', {}) or {}).get('currentId') or ''
    return f'v{SUMMARY_VERSION}:{current_id}:{len(messages)}'


def _build_transcript(messages: list[dict]) -> str:
    parts = []
    for m in messages:
        text = (get_content_from_message(m) or '').strip()
        if not text:
            continue
        if len(text) > MAX_MESSAGE_CHARS:
            text = text[:MAX_MESSAGE_CHARS] + '\n[...message truncated...]'
        parts.append(f'#### {m.get("role", "user").capitalize()}\n{text}\n')

    transcript = '\n'.join(parts)
    if len(transcript) <= MAX_TRANSCRIPT_CHARS:
        return transcript

    head = int(MAX_TRANSCRIPT_CHARS * HEAD_SHARE)
    tail = MAX_TRANSCRIPT_CHARS - head
    return transcript[:head] + '\n\n[...middle of the conversation omitted...]\n\n' + transcript[-tail:]


def _attached_file_names(messages: list[dict]) -> list[str]:
    names: list[str] = []
    seen = set()
    for m in messages:
        for f in m.get('files') or []:
            if not isinstance(f, dict):
                continue
            name = f.get('name') or (f.get('file') or {}).get('filename') or f.get('url')
            if not name or str(name).startswith('data:'):
                continue
            kind = f.get('type') or 'file'
            label = name if kind in ('file', 'image') else f'{name} ({kind})'
            if label not in seen:
                seen.add(label)
                names.append(label)
    return names


def _resolve_task_model(request: Request, chat: ChatModel, model_id: str | None) -> tuple[str | None, dict]:
    models = request.app.state.MODELS or {}
    if getattr(request.state, 'direct', False) and hasattr(request.state, 'model'):
        models = {**dict(models.items()), request.state.model['id']: request.state.model}

    candidates = [model_id] + list((chat.chat or {}).get('models') or [])
    for candidate in candidates:
        if candidate and candidate in models:
            return candidate, models
    # Any available model is better than no summary.
    return (next(iter(models), None), models)


def _extract_text(response: Any) -> str:
    if isinstance(response, dict):
        data = response
    elif hasattr(response, 'body'):
        try:
            data = json.loads(response.body)
        except Exception:
            return ''
    else:
        return ''
    try:
        return (data['choices'][0]['message']['content'] or '').strip()
    except (KeyError, IndexError, TypeError):
        return ''


async def _generate_summary(request: Request, chat: ChatModel, transcript: str, user, model_id: str | None) -> str:
    # Imported here: routers.tasks imports utils that import this module's neighbours.
    from open_webui.routers.tasks import apply_task_model_params, get_task_model_generation_config
    from open_webui.utils.chat import generate_chat_completion

    default_model_id, models = _resolve_task_model(request, chat, model_id)
    if not default_model_id:
        return ''

    task_model_id, task_model_params = await get_task_model_generation_config(default_model_id, models)

    payload = {
        'model': task_model_id,
        'messages': [
            {
                'role': 'user',
                'content': SUMMARY_PROMPT.format(title=chat.title or 'Untitled', transcript=transcript),
            }
        ],
        'stream': False,
        'metadata': {
            'task': str(TASKS.CHAT_REFERENCE_SUMMARY),
            'task_body': {'chat_id': chat.id},
        },
    }
    payload = apply_task_model_params(payload, models, task_model_id, task_model_params)

    response = await generate_chat_completion(request, form_data=payload, user=user)
    return _extract_text(response)


async def get_chat_reference_summary(
    request: Request | None,
    chat: ChatModel,
    user,
    model_id: str | None = None,
) -> str:
    """Return a compact, model-ready summary of `chat` for use as a reference.

    The caller is responsible for checking that `user` may read `chat`.
    """
    messages = _message_list(chat)
    if not messages:
        return ''

    fingerprint = _fingerprint(chat, messages)
    cached = (chat.meta or {}).get(META_KEY) or {}
    summary = cached.get('content') if cached.get('fingerprint') == fingerprint else None

    if not summary:
        transcript = _build_transcript(messages)
        if request is not None:
            try:
                summary = await _generate_summary(request, chat, transcript, user, model_id)
            except Exception:
                log.exception('Chat reference summary generation failed for chat %s', chat.id)

        if summary:
            await Chats.set_chat_meta_value_by_id(chat.id, META_KEY, {'fingerprint': fingerprint, 'content': summary})
        else:
            # Not cached, so a later reference retries generation.
            tail = transcript[-FALLBACK_CHARS:]
            summary = (
                '(A summary could not be generated; the most recent part of the conversation follows.)\n\n' + tail
            )

    files = _attached_file_names(messages)
    if files:
        summary += (
            '\n\n#### Files attached in that chat\n'
            'Their contents are not included here. Ask the user to re-attach any that are needed.\n'
            + '\n'.join(f'- {name}' for name in files)
        )

    return f'Summary of the earlier chat "{chat.title or "Untitled"}":\n\n{summary}'
