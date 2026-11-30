"""按群开关：宿主插件可以注册判定函数，插件自身不依赖任何业务插件。

例如在 NoneBot 里接入自己的群功能开关：

.. code-block:: python

    from nonebot_plugin_keyword_memes import register_switch_checker

    @register_switch_checker
    async def _check(group_id: int | None, switch: str) -> bool:
        return True  # 按自己的开关表判断这个群是否启用 switch

规则里的 ``switch`` 字段会原样传给判定函数；没有注册判定函数时一律视为开启。
"""

from __future__ import annotations

import inspect
from typing import Awaitable, Callable

SwitchChecker = Callable[[int | None, str], "bool | Awaitable[bool]"]

_checkers: list[SwitchChecker] = []


def register_switch_checker(checker: SwitchChecker) -> SwitchChecker:
    """注册一个判定函数，返回原函数，可当装饰器用。"""
    _checkers.append(checker)
    return checker


async def is_switch_enabled(group_id: int | None, switch: str) -> bool:
    """规则是否在当前群启用；未注册判定函数或判定异常时视为开启。"""
    if not switch:
        return True
    for checker in _checkers:
        try:
            result = checker(group_id, switch)
            if inspect.isawaitable(result):
                result = await result
        except Exception:  # noqa: BLE001 —— 开关异常不应阻断触发
            continue
        if result is False:
            return False
    return True


def clear_switch_checkers() -> None:
    """清空判定函数（测试用）。"""
    _checkers.clear()
