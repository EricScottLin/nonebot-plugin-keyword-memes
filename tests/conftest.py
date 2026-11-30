"""测试前的 NoneBot 初始化：插件包在导入时要求运行时已就绪。"""

import nonebot

nonebot.init(driver="nonebot.drivers.none")
