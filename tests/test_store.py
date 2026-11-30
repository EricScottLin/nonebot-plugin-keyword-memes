"""Store 的增删改查与匹配逻辑测试（不依赖 NoneBot 运行时）。"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nonebot_plugin_keyword_memes.store import Cooldown, Store, image_name, sniff_ext

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PNG2 = b"\x89PNG\r\n\x1a\n" + b"\x02" * 32
GIF = b"GIF89a" + b"\x01" * 32


def run(coro):
    return asyncio.run(coro)


def make_store(tmp_path: Path) -> Store:
    return Store(tmp_path / "keyword-memes")


def test_sniff_and_name():
    assert sniff_ext(PNG) == ".png"
    assert sniff_ext(GIF) == ".gif"
    assert sniff_ext(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == ".webp"
    assert sniff_ext(b"unknown") == ".jpg"
    assert image_name(PNG) == image_name(PNG)
    assert image_name(PNG) != image_name(PNG2)


def test_add_and_match(tmp_path):
    store = make_store(tmp_path)

    async def main():
        added, dup = await store.add_images("男的来了", [PNG, PNG2, PNG])
        assert (added, dup) == (2, 1)
        await store.add_images("冰冰冰", [GIF])

        assert store.match("男的来了") is not None
        assert store.match("哈哈男的来了是吧") is None          # exact 模式不命中句中
        assert store.match("哈哈男的来了是吧", contains=True) is not None
        assert store.match("无关的话") is None
        assert store.find("男的来了").images[0] == image_name(PNG)  # noqa: SIM118

    run(main())


def test_alias_shared_images(tmp_path):
    store = make_store(tmp_path)

    async def main():
        await store.add_images("那来一个", [PNG])
        rule, _ = await store.add_alias("那来一个", "那来一口")
        assert rule.triggers == ["那来一个", "那来一口"]
        # 别名查到的图与主词一致
        assert store.find("那来一口").images == store.find("那来一个").images
        # 往别名加图，主词也能看到
        await store.add_images("那来一口", [PNG2])
        assert len(store.find("那来一个").images) == 2
        # 取消别名不删图
        assert await store.remove_alias("那来一个", "那来一口") is True
        assert store.find("那来一口") is None
        assert len(store.find("那来一个").images) == 2

    run(main())


def test_alias_merges_two_rules(tmp_path):
    store = make_store(tmp_path)

    async def main():
        await store.add_images("A", [PNG])
        await store.add_images("B", [PNG2])
        rule, _ = await store.add_alias("A", "B")
        assert set(rule.triggers) == {"A", "B"}
        assert len(rule.images) == 2
        assert store.find("B").images == store.find("A").images
        assert len(store.rules()) == 1

    run(main())


def test_remove_keeps_shared_image(tmp_path):
    """同一张图挂在两条规则下时，删掉一条不能把文件删没。"""
    store = make_store(tmp_path)

    async def main():
        await store.add_images("甲", [PNG])
        await store.add_images("乙", [PNG])          # 同一张图（内容哈希相同）
        name = image_name(PNG)
        assert name in store.find("甲").images and name in store.find("乙").images

        await store.remove("甲")
        assert store.find("甲") is None
        assert name in store.find("乙").images
        # 文件仍在，乙还发得出来
        assert store.read_image(name) == PNG

        await store.remove("乙")
        assert store.read_image(name) is None       # 无人引用后才删文件

    run(main())


def test_remove_single_image(tmp_path):
    store = make_store(tmp_path)

    async def main():
        await store.add_images("多图", [PNG, PNG2])
        assert await store.remove("多图", 1) == 1
        assert len(store.find("多图").images) == 1
        assert await store.remove("多图", 9) == 0     # 越界不误删
        assert len(store.find("多图").images) == 1

    run(main())


def test_remove_primary_trigger_rejected(tmp_path):
    store = make_store(tmp_path)

    async def main():
        await store.add_images("主词", [PNG])
        await store.add_alias("主词", "别名")
        assert await store.remove_alias("主词", "主词") is False
        assert store.find("主词") is not None

    run(main())


def test_longest_trigger_wins(tmp_path):
    store = make_store(tmp_path)

    async def main():
        await store.add_images("男", [PNG])
        await store.add_images("男的来了", [PNG2])
        assert store.find(store.match("男的来了").triggers[0]).images == store.find("男的来了").images

    run(main())


def test_rules_reload_after_external_change(tmp_path):
    store = make_store(tmp_path)

    async def main():
        await store.add_images("热更新", [PNG])
        assert store.match("热更新") is not None
        # 直接改文件，模拟外部编辑（mtime 变化后应重新读盘）
        import json
        import os
        import time

        time.sleep(0.01)
        store.rules_file.write_text(
            json.dumps({"version": 1, "rules": []}, ensure_ascii=False), encoding="utf-8"
        )
        os.utime(store.rules_file, None)
        assert store.match("热更新") is None

    run(main())


def test_cooldown():
    cd = Cooldown()
    assert cd.hit("r1", 1, "u1", 0) is False        # 0 秒等于不限制
    assert cd.hit("r1", 1, "u1", 60) is False       # 首次通过
    assert cd.hit("r1", 1, "u1", 60) is True        # 冷却内拒绝
    assert cd.hit("r2", 1, "u1", 60) is False       # 不同规则互不影响
    assert cd.hit("r1", 2, "u1", 60) is False       # 不同群互不影响
    assert cd.hit("r1", 1, "u2", 60) is False       # 不同用户互不影响
