"""Interface language: Chinese (the source text) or English.

Every user-facing string is written in Chinese in the code and passed through
`tr`, which looks it up in EN when the language is English. Placeholders use
str.format: tr("在 {n} 种风格中随机展示", n=3). A missing translation falls
back to the Chinese text (and a test checks there are none).

The language comes from config `language`: "zh", "en", or "" = follow the
system (Chinese for any Chinese locale, English otherwise).
"""
from __future__ import annotations

LANGS = ("zh", "en")
LANGUAGE_CHOICES = ("",) + LANGS      # "" = follow the system

STYLE_LABELS = {
    "zh": {"gem": "宝石台", "prism": "宝石台·棱彩", "orbit": "星轨", "magic": "魔法阵",
           "crystal": "水晶球", "card": "抽卡出货", "holo": "全息投影", "random": "每次随机"},
    "en": {"gem": "Gem Stand", "prism": "Prism Gem", "orbit": "Orbit", "magic": "Magic Circle",
           "crystal": "Crystal Ball", "card": "Card Draw", "holo": "Hologram", "random": "Random"},
}

EN = {
    # tray
    "暂停": "Pause",
    "继续": "Resume",
    "风格": "Style",
    "设置…": "Settings…",
    "退出": "Quit",
    "每次随机（{n} 种）": "Random ({n})",
    "（已暂停）": " (paused)",
    # settings window
    "Vitrine 设置": "Vitrine Settings",
    "设置自动保存": "Changes are saved automatically",
    "重新预览": "Replay",
    "换一个": "Another one",
    "当前模式不支持 3D 预览": "3D preview is not available in this mode",
    "预览 · {style}": "Preview · {style}",
    " · 文件名示例": " · file name sample",
    "{style} · 独立设置": "{style} · this style only",
    "全局设置": "General",
    "效果强度": "Effects",
    "停留时间": "Hover delay",
    "展示大小": "Size",
    "帧率": "Frame rate",
    "{s:.1f} 秒": "{s:.1f} s",
    "小": "Small",
    "中": "Medium",
    "大": "Large",
    "登录 Windows 后自动运行": "Start with Windows",
    "开机自启设置失败：{ex}": "Could not change Start with Windows: {ex}",
    "文件名 · 全局": "File names · all styles",
    "在图标上显示文件名": "Show file names on icons",
    "字号": "Text size",
    "标准": "Normal",
    "可读性": "Readability",
    "自动": "Auto",
    "始终加底板": "Always on a plate",
    "跟随系统": "System",
    "季度报告 终稿.docx": "Quarterly report final.docx",
    # style gallery
    "展示风格": "Display style",
    "随机池  {n} / {total}": "Random pool  {n} / {total}",
    "完成": "Done",
    "编辑随机池 · {n} 种": "Edit random pool · {n}",
    "至少保留一种风格。": "Keep at least one style.",
    "勾选参与随机的风格，至少保留一种。": "Tick the styles to pick from at random. Keep at least one.",
    "仅展示{style}。": "Only {style} is shown.",
    "在 {n} 种风格中随机展示，相邻两次不重复。": "A random pick from {n} styles, never the same one twice in a row.",
    "点击卡片切换风格。选择「每次随机」启用随机池。": "Click a card to switch styles. Choose “Random” to use the random pool.",
    "全部选中": "Select all",
    "至少保留一种风格": "Keep at least one style",
    # notices (main.py)
    "3D 显示出错，已改用简化的 2D 效果（图标放大加光圈）。\n重启 Vitrine 会再试 3D。详情见日志：\n{log}":
        "3D display failed, so Vitrine switched to a simpler 2D effect (an enlarged icon with a glow).\n"
        "Restart Vitrine to try 3D again. Details are in the log:\n{log}",
    "这台电脑上无法使用 3D 显示（OpenGL 3.3 初始化失败），已改用简化的 2D 效果（图标放大加光圈）。\n原因：{reason}\n详情见日志：\n{log}":
        "3D display is not available on this computer (OpenGL 3.3 could not start), so Vitrine uses a "
        "simpler 2D effect (an enlarged icon with a glow).\nReason: {reason}\nDetails are in the log:\n{log}",
}

_lang = "zh"


def system_language() -> str:
    """"zh" for a Chinese system locale, else "en"."""
    from PySide6.QtCore import QLocale
    return "zh" if QLocale.system().language() == QLocale.Language.Chinese else "en"


def resolve(setting: str) -> str:
    """The language a config value means ("" follows the system)."""
    return setting if setting in LANGS else system_language()


def set_language(lang: str) -> None:
    global _lang
    _lang = lang if lang in LANGS else "zh"


def language() -> str:
    return _lang


def tr(text: str, **kw) -> str:
    out = EN.get(text, text) if _lang == "en" else text
    return out.format(**kw) if kw else out


def style_label(key: str) -> str:
    return STYLE_LABELS[_lang][key]
