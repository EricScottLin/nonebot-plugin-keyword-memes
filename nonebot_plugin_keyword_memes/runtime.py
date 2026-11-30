"""运行时单例：数据目录与 Store 实例。"""

from __future__ import annotations

from nonebot.log import logger

from .config import get_config
from .store import Store

_store: Store | None = None


def get_store() -> Store:
    """取全局 Store（首次调用时按配置初始化数据目录）。"""
    global _store
    if _store is not None:
        return _store
    data_dir = get_config().data_dir
    if data_dir is None:
        try:
            from nonebot_plugin_localstore import get_plugin_data_dir

            data_dir = get_plugin_data_dir()
        except Exception as e:  # noqa: BLE001 —— 没有 localstore 时退到当前目录
            logger.warning(f"[keyword_memes] 无法获取插件数据目录，改用 ./data：{e}")
            from pathlib import Path

            data_dir = Path.cwd() / "data" / "nonebot_plugin_keyword_memes"
    _store = Store(data_dir)
    logger.debug(f"[keyword_memes] 数据目录：{data_dir}")
    return _store


def set_store(store: Store | None) -> None:
    """替换全局 Store（测试用）。"""
    global _store
    _store = store
