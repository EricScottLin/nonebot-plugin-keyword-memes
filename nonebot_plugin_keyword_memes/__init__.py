"""关键词梗图：群里整句说出触发词，就随机发一张对应的表情包。

- 触发词支持别名（同一规则多个写法）、整句/包含两种匹配
- 图片按内容哈希去重，上传后自动落盘到插件数据目录
- 管理命令默认只对超级用户开放，可配置
- 按群开关可通过 :func:`register_switch_checker` 接入宿主自己的开关系统
"""

from nonebot import require

require("nonebot_plugin_localstore")

from nonebot.plugin import PluginMetadata  # noqa: E402

from .config import Config  # noqa: E402

from . import commands as commands  # noqa: E402,F401
from . import trigger as trigger  # noqa: E402,F401
from .switch import (  # noqa: E402,F401
    register_switch_checker,
    is_switch_enabled,
)

__plugin_meta__ = PluginMetadata(
    name="关键词梗图",
    description="群里整句说出触发词就随机发一张对应表情包；支持别名、去重与按群开关",
    usage="""\
（群聊里整句说出触发词，会随机发一张对应的梗图）
/梗                 查看用法
/梗 列表            查看全部触发词与图片数量
/梗 查看 <触发词>   逐张预览，带序号
/梗 添加 <触发词>   附一张图或回复一张图上传（默认仅超级用户）
/梗 删除 <触发词> [序号]  删单张；不带序号删整组
/梗 别名 <触发词> <别名>  加别名，两个写法共用同一批图
/梗 去别名 <触发词> <别名> 取消别名，图片保留""",
    type="application",
    homepage="https://github.com/EricScottLin/nonebot-plugin-keyword-memes",
    config=Config,
    supported_adapters={"~onebot.v11"},
)
