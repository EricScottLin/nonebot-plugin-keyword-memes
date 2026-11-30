"""群聊触发：整句命中触发词 → 随机发一张梗图。"""

from __future__ import annotations

import random

import nonebot
from nonebot import on_message
from nonebot.adapters.onebot.v11 import GroupMessageEvent, MessageSegment

from .config import get_config
from .runtime import get_store
from .store import Cooldown
from .switch import is_switch_enabled

_cooldown = Cooldown()

def _command_starts() -> tuple[str, ...]:
    """命令前缀；NoneBot 未初始化时按「/」处理。"""
    try:
        starts = nonebot.get_driver().config.command_start or {"/"}
    except ValueError:
        starts = {"/"}
    return tuple(s for s in starts if s)


async def _keyword_rule(event: GroupMessageEvent) -> bool:
    text = event.get_plaintext().strip()
    if not text:
        return False
    starts = _command_starts()
    if starts and text.startswith(starts):
        return False
    rule = get_store().match(text, contains=get_config().keyword_memes_match == "contains")
    if rule is None:
        return False
    return await is_switch_enabled(event.group_id, rule.switch)


keyword_reply = on_message(
    rule=_keyword_rule,
    priority=get_config().keyword_memes_priority,
    block=get_config().keyword_memes_block,
)


@keyword_reply.handle()
async def handle_keyword(event: GroupMessageEvent) -> None:
    text = event.get_plaintext().strip()
    store = get_store()
    rule = store.match(text, contains=get_config().keyword_memes_match == "contains")
    if rule is None:
        return
    if _cooldown.hit(rule.id, event.group_id, event.get_user_id(), get_config().keyword_memes_cooldown):
        return

    limit = get_config().keyword_memes_max_send_bytes
    candidates = [name for name in rule.images if (store.image_path(name).stat().st_size if store.image_path(name).is_file() else 0) <= limit]
    if not candidates:
        return
    data = store.read_image(random.choice(candidates))
    if data is None:
        return
    await keyword_reply.finish(MessageSegment.image(data))
