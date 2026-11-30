"""端到端冒烟测试：真实加载插件，走一遍「上传 → 群聊触发」。"""

import asyncio
from pathlib import Path

import nonebot
from nonebot.adapters.onebot.v11 import Adapter, Bot as OneBotBot
from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message, MessageSegment
from nonebot.adapters.onebot.v11.event import Sender
from nonebot.message import handle_event

from nonebot_plugin_keyword_memes.runtime import set_store
from nonebot_plugin_keyword_memes.store import Store

SELF_ID = "10000"
GROUP = 123456
ADMIN = 10001

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _prepare(tmp_path: Path) -> None:
    driver = nonebot.get_driver()
    driver.config.superusers = {str(ADMIN)}
    if not driver._adapters:  # 只注册一次
        driver.register_adapter(Adapter)
    if nonebot.get_plugin("nonebot_plugin_keyword_memes") is None:
        nonebot.load_plugin("nonebot_plugin_keyword_memes")
    set_store(Store(tmp_path / "keyword-memes"))


class FakeBot(OneBotBot):
    def __init__(self) -> None:
        self._adapter = next(iter(nonebot.get_driver()._adapters.values()))
        super().__init__(self._adapter, SELF_ID)
        self.calls: list[tuple[str, dict]] = []

    async def call_api(self, api: str, **data):  # type: ignore[override]
        self.calls.append((api, data))
        return {"message_id": 1}


def make_event(msg) -> GroupMessageEvent:
    message = msg if isinstance(msg, Message) else Message(msg)
    return GroupMessageEvent(
        time=1700000000,
        self_id=SELF_ID,
        post_type="message",
        sub_type="normal",
        user_id=ADMIN,
        group_id=GROUP,
        message=message,
        original_message=message,
        message_type="group",
        raw_message=str(message),
        font=1,
        message_id=1,
        sender=Sender(user_id=ADMIN, nickname="测试", role="admin"),
    )


def sent_images(bot: FakeBot) -> int:
    return sum(
        1
        for api, data in bot.calls
        if api == "send_msg" and any(seg.type == "image" for seg in data["message"])
    )


def test_upload_then_trigger(tmp_path):
    _prepare(tmp_path)

    async def main():
        bot = FakeBot()
        await handle_event(
            bot,
            make_event(
                Message([MessageSegment.text("/梗 添加 男的来了"), MessageSegment.image(PNG)])
            ),
        )
        replies = [
            data["message"].extract_plain_text()
            for api, data in bot.calls
            if api == "send_msg"
        ]
        assert any("新增 1 张" in text for text in replies), replies

        bot = FakeBot()
        await handle_event(bot, make_event("男的来了"))
        assert sent_images(bot) == 1

        # 整句模式：句中提到不触发
        bot = FakeBot()
        await handle_event(bot, make_event("哈哈男的来了是吧"))
        assert sent_images(bot) == 0

        # 别名
        bot = FakeBot()
        await handle_event(bot, make_event("/梗 别名 男的来了 男德"))
        bot = FakeBot()
        await handle_event(bot, make_event("男德"))
        assert sent_images(bot) == 1

    asyncio.run(main())
