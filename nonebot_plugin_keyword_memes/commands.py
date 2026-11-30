"""管理命令：/梗 列表 | 查看 | 添加 | 删除 | 别名 | 去别名。"""

from __future__ import annotations

import base64
from pathlib import Path

import nonebot
from nonebot import on_command
from nonebot.adapters.onebot.v11 import (
    Bot,
    GroupMessageEvent,
    Message,
    MessageEvent,
    MessageSegment,
)
from nonebot.log import logger
from nonebot.params import CommandArg

from .config import get_config
from .runtime import get_store

HELP = """📚 关键词梗图
群聊里整句说出触发词，就会随机发一张对应的图。
/梗 列表                  查看全部触发词
/梗 查看 <触发词>          逐张预览
/梗 添加 <触发词>          附一张图或回复一张图上传
/梗 删除 <触发词> [序号]   删单张；不带序号删整组
/梗 别名 <触发词> <别名>   加别名（两个写法共用同一批图）
/梗 去别名 <触发词> <别名> 取消别名（图片保留）"""

# 只对「删除」子命令启用「末尾数字 = 序号」，避免触发词本身是数字时被误拆
_INDEX_SUBCOMMANDS = {"删除", "清空", "del"}


def _is_superuser(event: MessageEvent) -> bool:
    supers = {str(uid) for uid in (nonebot.get_driver().config.superusers or set())}
    return str(event.get_user_id()) in supers


def _allowed(event: MessageEvent) -> bool:
    return get_config().keyword_memes_upload != "superuser" or _is_superuser(event)


def _parse(msg: Message) -> tuple[str, str, str]:
    """拆出 ``(子命令, 触发词, 序号/前缀)``，触发词允许包含空格。"""
    parts = msg.extract_plain_text().strip().split()
    if not parts:
        return "", "", ""
    sub, rest = parts[0], parts[1:]
    if sub not in _INDEX_SUBCOMMANDS:
        return sub, " ".join(rest).strip(), ""
    index = ""
    if len(rest) >= 2 and rest[-1].isdigit():
        index, rest = rest[-1], rest[:-1]
    return sub, " ".join(rest).strip(), index


def _images_of(event: MessageEvent) -> list[str]:
    """取消息里的图片（含引用消息里的），返回 url/file 列表。"""
    urls: list[str] = []
    sources = [event.get_message()]
    reply = getattr(event, "reply", None)
    if reply is not None:
        sources.append(reply.message)
    for source in sources:
        for seg in source:
            if seg.type != "image":
                continue
            url = seg.data.get("url") or seg.data.get("file")
            if url:
                urls.append(str(url))
    return urls


async def _download(bot: Bot, url: str) -> bytes | None:
    """下载图片；超过配置上限直接放弃，避免占满内存。"""
    limit = get_config().keyword_memes_max_upload_bytes
    try:
        if url.startswith("base64://"):
            data = base64.b64decode(url[len("base64://") :])
            return data if len(data) <= limit else None
        if url.startswith(("http://", "https://")):
            import httpx

            async with httpx.AsyncClient(
                timeout=get_config().keyword_memes_timeout, follow_redirects=True
            ) as client:
                async with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in resp.aiter_bytes():
                        size += len(chunk)
                        if size > limit:
                            return None
                        chunks.append(chunk)
                    return b"".join(chunks)
        result = await bot.call_api("get_image", file=url)
        if isinstance(result, dict):
            path = result.get("file")
            if path and Path(path).is_file():
                data = Path(path).read_bytes()
                return data if len(data) <= limit else None
    except Exception as e:  # noqa: BLE001 —— 单张图片失败不影响其他图片
        logger.warning(f"[keyword_memes] 下载图片失败：{type(e).__name__}: {e}")
    return None


meme_cmd = on_command(
    get_config().keyword_memes_command,
    aliases=set(get_config().keyword_memes_aliases),
    priority=4,
    block=True,
)


@meme_cmd.handle()
async def handle_meme(
    bot: Bot, event: MessageEvent, arg: Message = CommandArg()
) -> None:
    sub, trigger, index = _parse(arg)
    store = get_store()

    if sub in ("", "帮助", "help"):
        await meme_cmd.finish(HELP)

    if not _allowed(event):
        await meme_cmd.finish("该操作仅对机器人主人开放。")

    if sub in ("列表", "list"):
        rules = [r for r in store.rules() if r.triggers]
        if not rules:
            await meme_cmd.finish("梗图库还是空的，用 /梗 添加 <触发词> 上传。")
        lines = []
        for rule in sorted(rules, key=lambda r: r.triggers[0]):
            main = rule.triggers[0]
            alias = f"（别名：{'、'.join(rule.triggers[1:])}）" if len(rule.triggers) > 1 else ""
            lines.append(f"· {main}（{len(rule.images)} 张）{alias}")
        await meme_cmd.finish("📚 触发词：\n" + "\n".join(lines))

    if sub in ("查看", "详情", "show"):
        if not trigger:
            await meme_cmd.finish("用法：/梗 查看 <触发词>")
        rule = store.find(trigger)
        if rule is None:
            await meme_cmd.finish(f"没有「{trigger}」这个触发词。")
        if not rule.images:
            await meme_cmd.finish(f"「{trigger}」还没有图片。")
        await meme_cmd.send(
            f"📚「{rule.triggers[0]}」共 {len(rule.images)} 张"
            f"\n要删哪张就发：/梗 删除 {rule.triggers[0]} <序号>"
        )
        for i, name in enumerate(rule.images, 1):
            data = store.read_image(name)
            if data is None:
                await meme_cmd.send(f"第 {i} 张：文件丢失（{name}）")
                continue
            await meme_cmd.send(
                Message(MessageSegment.text(f"第 {i} 张")) + MessageSegment.image(data)
            )
        await meme_cmd.finish("预览完啦～")

    if sub in ("添加", "上传", "add"):
        if not trigger:
            await meme_cmd.finish("用法：/梗 添加 <触发词>（附一张图或回复一张图）")
        urls = _images_of(event)
        if not urls:
            await meme_cmd.finish("没找到图片：请带上图片，或回复一条带图片的消息。")
        fetched = [d for d in [await _download(bot, u) for u in urls] if d]
        if not fetched:
            await meme_cmd.finish("图片下载失败或超过大小上限，没有保存。")
        added, dup = await store.add_images(trigger, fetched)
        total = len(store.find(trigger).images) if store.find(trigger) else 0
        summary = (
            f"✅「{trigger}」新增 {added} 张"
            + (f"，重复 {dup} 张已跳过" if dup else "")
            + f"，现在共 {total} 张。"
        )
        msg = Message(MessageSegment.text(summary))
        for data in fetched[:4]:
            msg += MessageSegment.image(data)
        await meme_cmd.finish(msg)

    if sub in ("别名", "alias"):
        words = trigger.split()
        if not words:
            await meme_cmd.finish("用法：/梗 别名 <触发词> <别名>")
        main_word = words[0]
        alias_word = " ".join(words[1:]).strip()
        if not alias_word:
            rule = store.find(main_word)
            if rule is None or len(rule.triggers) <= 1:
                await meme_cmd.finish(f"「{main_word}」还没有别名。")
            await meme_cmd.finish(
                f"🔗「{rule.triggers[0]}」的别名：{'、'.join(rule.triggers[1:])}"
                "（共用同一批图）"
            )
        rule, _ = await store.add_alias(main_word, alias_word)
        await meme_cmd.finish(
            f"🔗「{main_word}」⇄「{alias_word}」已关联，"
            f"现在任一个都能触发，共用 {len(rule.images)} 张图。"
        )

    if sub in ("去别名", "删别名", "unalias"):
        words = trigger.split()
        if len(words) < 2:
            await meme_cmd.finish("用法：/梗 去别名 <触发词> <别名>")
        main_word, alias_word = words[0], " ".join(words[1:]).strip()
        if not await store.remove_alias(main_word, alias_word):
            await meme_cmd.finish(f"「{main_word}」下没有别名「{alias_word}」。")
        await meme_cmd.finish(
            f"🔗 已取消「{main_word}」与「{alias_word}」的关联（图片都还在）。"
        )

    if sub in ("删除", "清空", "del"):
        if not trigger:
            await meme_cmd.finish("用法：/梗 删除 <触发词> [序号]")
        rule = store.find(trigger)
        if rule is None:
            await meme_cmd.finish(f"没有「{trigger}」这个触发词。")
        if not index:
            removed = await store.remove(trigger)
            await meme_cmd.finish(
                f"🗑️ 已删除「{trigger}」的全部 {removed} 张图。\n"
                f"只想删某一张：/梗 查看 {trigger} 看序号，再 /梗 删除 {trigger} <序号>"
            )
        if not index.isdigit():
            await meme_cmd.finish("序号必须是数字，先发 /梗 查看 <触发词> 看序号。")
        pos = int(index)
        if not 1 <= pos <= len(rule.images):
            await meme_cmd.finish(f"「{trigger}」只有 {len(rule.images)} 张，序号要在 1~{len(rule.images)} 之间。")
        await store.remove(trigger, pos)
        left = len(store.find(trigger).images) if store.find(trigger) else 0
        await meme_cmd.finish(f"🗑️ 已删除第 {pos} 张，还剩 {left} 张。")

    await meme_cmd.finish(HELP)
