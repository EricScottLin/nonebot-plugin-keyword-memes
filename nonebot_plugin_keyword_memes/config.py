"""插件配置。"""

from pathlib import Path
from typing import Literal

from nonebot import get_plugin_config
from pydantic import BaseModel, Field


class Config(BaseModel):
    """关键词梗图配置，全部可在 ``.env`` 中用 ``KEYWORD_MEMES_`` 前缀覆盖。"""

    keyword_memes_command: str = Field(
        default="梗",
        description="管理命令名（不带命令前缀），例如 /梗 列表",
    )
    keyword_memes_aliases: set[str] = Field(
        default={"梗图"},
        description="管理命令的别名",
    )
    keyword_memes_match: Literal["exact", "contains"] = Field(
        default="exact",
        description="触发方式：exact 整句相等，contains 包含即触发",
    )
    keyword_memes_cooldown: float = Field(
        default=0.0,
        ge=0.0,
        description="同一人同一群触发冷却（秒），0 表示不限制",
    )
    keyword_memes_priority: int = Field(
        default=9,
        ge=1,
        le=100,
        description="触发响应器优先级（数字越小越先执行）",
    )
    keyword_memes_block: bool = Field(
        default=False,
        description="命中后是否阻止同优先级及更低优先级的响应器",
    )
    keyword_memes_upload: Literal["superuser", "everyone"] = Field(
        default="superuser",
        description="谁能上传/删除：superuser 仅超级用户，everyone 所有人",
    )
    keyword_memes_max_upload_bytes: int = Field(
        default=8_000_000,
        ge=1,
        description="单张图片上传大小上限（字节）",
    )
    keyword_memes_max_send_bytes: int = Field(
        default=2_500_000,
        ge=1,
        description="单张图片发送大小上限（字节，过大的图不参与随机）",
    )
    keyword_memes_timeout: float = Field(
        default=15.0,
        gt=0,
        description="下载上传图片的超时时间（秒）",
    )
    keyword_memes_data_dir: str = Field(
        default="",
        description="自定义数据目录（留空使用 localstore 的插件数据目录）",
    )

    @property
    def data_dir(self) -> Path | None:
        return Path(self.keyword_memes_data_dir).expanduser() if self.keyword_memes_data_dir else None


_config: Config | None = None


def get_config() -> Config:
    """延迟读取配置：导入包时不需要 NoneBot 已经 init（方便单测与工具脚本）。"""
    global _config
    if _config is None:
        _config = get_plugin_config(Config)
    return _config


def set_config(config: Config | None) -> None:
    """覆盖配置（测试用）。"""
    global _config
    _config = config
