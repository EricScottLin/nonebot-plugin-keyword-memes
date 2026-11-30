"""关键词梗图库：规则（触发词/别名 → 图片）的读写与增删。

只依赖标准库，方便单独测试；数据目录由调用方注入（插件里来自 localstore）。

磁盘结构::

    <data_dir>/rules.json          {"version": 1, "rules": [Rule, ...]}
    <data_dir>/images/<hash>.<ext> 图片本体（内容哈希命名，天然去重）

规则结构::

    {"id": "r-1a2b3c", "triggers": ["男的来了", "男德"], "images": ["ab12cd34.gif"],
     "switch": "meme_reply", "cooldown": 0, "enabled": true}

- ``triggers`` 第一个是主触发词，其余都是别名；别名与主词共用同一批图片，
  因此「别名」只是同一规则里的另一个字符串，不需要双向链接表。
- ``switch`` 是宿主的功能开关名（可选），由宿主提供的判定函数决定本群是否启用。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_FORMAT_VERSION = 1

# 按文件头嗅探真实格式（QQ 图片的扩展名经常与实际内容不符）
_EXT_MAP: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
)


def sniff_ext(data: bytes) -> str:
    """按文件头返回扩展名；WebP 单独判断，未知格式按 jpg 处理。"""
    for magic, ext in _EXT_MAP:
        if data.startswith(magic):
            return ext
    if len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return ".jpg"


def image_name(data: bytes) -> str:
    """图片的文件名：内容哈希前 16 位 + 嗅探出的扩展名。"""
    digest = hashlib.sha256(data).hexdigest()[:16]
    return f"{digest}{sniff_ext(data)}"


@dataclass
class Rule:
    """一条触发规则。"""

    id: str
    triggers: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    switch: str = ""
    cooldown: float = 0.0
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "triggers": list(self.triggers),
            "images": list(self.images),
            "switch": self.switch,
            "cooldown": self.cooldown,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Rule":
        triggers = [str(t).strip() for t in raw.get("triggers") or [] if str(t).strip()]
        return cls(
            id=str(raw.get("id") or f"r-{secrets.token_hex(4)}"),
            triggers=triggers,
            images=[str(i) for i in raw.get("images") or []],
            switch=str(raw.get("switch") or ""),
            cooldown=float(raw.get("cooldown") or 0),
            enabled=bool(raw.get("enabled", True)),
        )


class Store:
    """规则存储。读写都在同一把锁内串行，写盘用临时文件 + 原子替换。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.rules_file = self.data_dir / "rules.json"
        self.images_dir = self.data_dir / "images"
        self._lock = asyncio.Lock()
        self._cache: list[Rule] | None = None
        self._cache_mtime: float = 0.0

    # ------------------------------------------------------------ 读
    def rules(self) -> list[Rule]:
        """返回全部规则（带 mtime 缓存，外部改文件也能感知）。"""
        mtime = self.rules_file.stat().st_mtime if self.rules_file.is_file() else 0.0
        if self._cache is not None and mtime == self._cache_mtime:
            return list(self._cache)
        raw: list[dict[str, Any]] = []
        if self.rules_file.is_file():
            try:
                data = json.loads(self.rules_file.read_text(encoding="utf-8"))
                raw = data.get("rules") if isinstance(data, dict) else data
            except Exception:  # noqa: BLE001 —— 文件损坏时按空库处理，不影响机器人
                raw = []
        if not isinstance(raw, list):
            raw = []
        self._cache = [Rule.from_dict(item) for item in raw if isinstance(item, dict)]
        self._cache_mtime = mtime
        return list(self._cache)

    def find(self, trigger: str) -> Rule | None:
        """按触发词（含别名）精确查规则。"""
        trigger = trigger.strip()
        if not trigger:
            return None
        for rule in self.rules():
            if trigger in rule.triggers:
                return rule
        return None

    def match(self, text: str, contains: bool = False) -> Rule | None:
        """按规则表匹配一条群消息。

        ``contains=False``（默认）要求整句等于某个触发词；``True`` 时只要包含
        就命中。多个规则同时命中时，取**最长触发词**（更具体的优先）。
        """
        text = (text or "").strip()
        if not text:
            return None
        best: tuple[int, Rule] | None = None
        for rule in self.rules():
            if not rule.enabled:
                continue
            for trigger in rule.triggers:
                hit = trigger in text if contains else trigger == text
                if not hit:
                    continue
                if best is None or len(trigger) > best[0]:
                    best = (len(trigger), rule)
                break
        return best[1] if best else None

    def triggers(self) -> list[str]:
        """全部触发词（主词 + 别名），长词在前。"""
        words = {t for rule in self.rules() for t in rule.triggers}
        return sorted(words, key=len, reverse=True)

    def image_path(self, name: str) -> Path:
        return self.images_dir / name

    def read_image(self, name: str) -> bytes | None:
        path = self.image_path(name)
        try:
            return path.read_bytes() if path.is_file() else None
        except OSError:
            return None

    # ------------------------------------------------------------ 写
    def _save(self, rules: list[Rule]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": _FORMAT_VERSION,
            "rules": [rule.to_dict() for rule in rules if rule.triggers],
        }
        tmp = self.rules_file.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        tmp.replace(self.rules_file)
        self._cache = None

    async def add_images(self, trigger: str, images: list[bytes]) -> tuple[int, int]:
        """给触发词追加图片，返回 ``(新增数, 重复跳过数)``。

        触发词不存在时新建规则。图片按内容哈希命名，同一张图不会重复入库。
        """
        trigger = trigger.strip()
        if not trigger:
            raise ValueError("触发词不能为空")
        added = dup = 0
        async with self._lock:
            rules = self.rules()
            rule = next((r for r in rules if trigger in r.triggers), None)
            if rule is None:
                rule = Rule(id=f"r-{secrets.token_hex(4)}", triggers=[trigger])
                rules.append(rule)
            for data in images:
                name = image_name(data)
                if name in rule.images:
                    dup += 1
                    continue
                self.images_dir.mkdir(parents=True, exist_ok=True)
                self.image_path(name).write_bytes(data)
                rule.images.append(name)
                added += 1
            self._save(rules)
        return added, dup

    async def add_alias(self, trigger: str, alias: str) -> tuple[Rule, bool]:
        """给触发词加别名，返回 ``(规则, 是否新加)``。

        别名已被别的规则占用时，两条规则合并（图片取并集）。
        """
        trigger, alias = trigger.strip(), alias.strip()
        if not trigger or not alias:
            raise ValueError("触发词和别名都不能为空")
        async with self._lock:
            rules = self.rules()
            target = next((r for r in rules if trigger in r.triggers), None)
            owner = next((r for r in rules if alias in r.triggers), None)

            if target is None and owner is None:
                target = Rule(id=f"r-{secrets.token_hex(4)}", triggers=[trigger])
                rules.append(target)
            elif target is None:
                target = owner
                if trigger not in target.triggers:
                    target.triggers.append(trigger)
            is_new = alias not in target.triggers
            if owner is not None and owner is not target:
                for name in owner.images:
                    if name not in target.images:
                        target.images.append(name)
                for word in owner.triggers:
                    if word not in target.triggers:
                        target.triggers.append(word)
                rules.remove(owner)
            if is_new:
                target.triggers.append(alias)
            self._save(rules)
            return target, True if (is_new or owner is not None) else False

    async def remove_alias(self, trigger: str, alias: str) -> bool:
        """删除别名（不删图）。别名是主词时拒绝，避免把规则删空。"""
        trigger, alias = trigger.strip(), alias.strip()
        async with self._lock:
            rules = self.rules()
            rule = next((r for r in rules if trigger in r.triggers), None)
            if rule is None or alias not in rule.triggers or alias == trigger:
                return False
            rule.triggers.remove(alias)
            self._save(rules)
            return True

    async def remove(self, trigger: str, index: int | None = None) -> int:
        """删除图片（``index`` 从 1 开始，None 表示整条规则）。

        返回删除的图片数量。图片文件只有在没有任何规则引用时才真正删除，
        避免同一张图挂在两个触发词下时被误删。
        """
        trigger = trigger.strip()
        async with self._lock:
            rules = self.rules()
            rule = next((r for r in rules if trigger in r.triggers), None)
            if rule is None:
                return 0
            if index is None:
                removed_names = list(rule.images)
                rules.remove(rule)
            else:
                if not 1 <= index <= len(rule.images):
                    return 0
                removed_names = [rule.images.pop(index - 1)]
            referenced = {name for r in rules for name in r.images}
            for name in removed_names:
                if name in referenced:
                    continue
                try:
                    self.image_path(name).unlink(missing_ok=True)
                except OSError:
                    pass
            self._save(rules)
            return len(removed_names)


class Cooldown:
    """按 (规则, 群, 用户) 计冷却；只保留最近用过的键，避免无限增长。"""

    def __init__(self, max_entries: int = 4096) -> None:
        self._last: dict[tuple[str, int | None, str], float] = {}
        self._max_entries = max_entries

    def hit(self, rule_id: str, group_id: int | None, user_id: str, seconds: float) -> bool:
        """返回 True 表示还在冷却中，本次应跳过。"""
        if seconds <= 0:
            return False
        key = (rule_id, group_id, user_id)
        now = time.time()
        if now - self._last.get(key, 0.0) < seconds:
            return True
        self._last[key] = now
        if len(self._last) > self._max_entries:
            # 丢掉最旧的一半，简单且够用
            oldest = sorted(self._last.items(), key=lambda kv: kv[1])
            for old_key, _ in oldest[: len(oldest) // 2]:
                self._last.pop(old_key, None)
        return False

    def clear(self) -> None:
        self._last.clear()
