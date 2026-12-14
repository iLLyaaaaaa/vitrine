# Vitrine

[English](README.md) | 中文

鼠标在桌面图标上停一下，图标就会从原位浮起来，变成实时渲染的 3D 物体；鼠标移开，它就收回原位。

Vitrine 常驻在托盘里，只处理 Windows 桌面上的图标（文件、文件夹、快捷方式），不处理任务栏和开始菜单。

## 展示风格

| 风格 | 效果 |
|---|---|
| 宝石台 | 图标变成有厚度、带金属倒角的亚克力徽章，在发光底座上转动，周围有光束、波纹和闪光。 |
| 宝石台·棱彩 | 同样的徽章，放在多面体底座上，颜色取自图标本身。 |
| 星轨 | 图标背后有两条倾斜的轨道，带行星、小太阳、星尘和星云。 |
| 魔法阵 | 图标下方先亮起紫色法阵，再展开金色符文和几何图案。 |
| 水晶球 | 图标悬浮在实心玻璃球里，球放在黄铜底座上，带折射的极光。 |
| 抽卡出货 | 卡牌背面朝上浮起，蓄力后翻面。每次展示随机抽一个稀有度：SR、SSR、UR 或 SP。 |
| 全息投影 | 投影底座从下往上把图标“打印”出来，带扫描边，中途闪一次短暂的故障。 |
| 每次随机 | 从你选定的风格池里随机挑一个，相邻两次不重复。 |

文件夹、文档和指向它们的快捷方式，会在物体上印出文件名，方便分辨长得一样的图标。照片和视频有自己的缩略图，不印名字。

## 功能

- 每种风格分别记住自己的效果强度和展示大小。
- 文件名可以显示或隐藏，字号分小、标准、大三档，还可以设成始终加底板。
- 界面支持中文和英文，也可以跟随系统语言。
- 停留时间 0.3 到 1.5 秒可调，帧率可选 30 或 60，可以开机自启，也可以在托盘里暂停。
- 按下任意鼠标键会立即收回，不会挡住点击、拖动和右键菜单。展示窗口完全点击穿透，也不抢焦点。
- 全屏游戏、视频或演示时不会触发。
- 显卡不支持 OpenGL 3.3 时，自动改用简化的 2D 效果（图标放大加光圈）。
- 空闲时 CPU 约 0%，只有展示时才渲染。

## 运行要求

- Windows 10 或 11，64 位
- 支持 OpenGL 3.3 的显卡
- 从源码运行需要 Python 3.10 或更高版本

## 从源码运行

```powershell
git clone <本仓库地址>
cd vitrine
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python main.py
```

启动后 Vitrine 出现在托盘里。双击托盘图标，或者右键选「设置…」，就能切换风格、调整其他选项。设置改动立即生效，并自动保存。

命令行参数只对这一次运行有效，不会改动保存的设置；Vitrine 已经在运行时不起作用：

```powershell
.\.venv\Scripts\python main.py --style card      # gem、prism、orbit、magic、crystal、card、holo 或 random
.\.venv\Scripts\python main.py --fx 50           # 效果强度 0-100
.\.venv\Scripts\python main.py --size large      # small、medium 或 large
.\.venv\Scripts\python main.py --dwell 800       # 停留时间，毫秒（300-1500）
.\.venv\Scripts\python main.py --fps 30          # 30 或 60
.\.venv\Scripts\python main.py --settings        # 打开设置窗口（已在运行时打开那一份的设置）
.\.venv\Scripts\python main.py --quit            # 退出正在运行的 Vitrine
.\.venv\Scripts\python main.py --no-gl           # 使用 2D 简化效果
```

同一时间只运行一份。再次启动时，会打开正在运行那一份的设置窗口。

## 打包成 exe

```powershell
.\.venv\Scripts\python tools\build.py
```

脚本用 PyInstaller 生成 `dist\Vitrine\Vitrine.exe` 并自检。要在别的电脑上用，把整个 `dist\Vitrine` 文件夹拷过去即可，那台电脑不需要装 Python。打包工具的版本固定在 `requirements-build.txt` 里，缺少时脚本会自动安装。

## 测试

```powershell
.\.venv\Scripts\python -m pytest -q
```

部分测试会用 OpenGL 渲染，需要可用的显卡驱动。

## 设置、日志和隐私

- 设置：`%APPDATA%\Vitrine\config.json`
- 日志：`%APPDATA%\Vitrine\logs\`
- 开机自启会在 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 下写一个值，关闭时删除，不需要管理员权限。

Vitrine 不联网。它通过 Windows UI Automation 读取桌面图标的名字和位置，通过 Windows Shell 获取图标，不读取其他程序的内存，也不安装全局钩子。

## 工作原理

1. 每 50 毫秒读一次光标位置。光标停在桌面图标列表上时，用 UI Automation 取得图标的名字和矩形。
2. 通过 Windows Shell 取 256 像素的图标，裁掉透明边，再按形状生成圆角盒或沿轮廓的距离场。
3. 每种风格都在离屏 OpenGL 里做光线步进和合成，读回后画在图标上方一个透明、点击穿透、置顶的窗口里。

源码结构：`main.py`（入口），`vitrine/`（应用、悬停检测、图标处理、设置、托盘），`vitrine/renderer/`（场景、时间线和 GLSL 着色器），`tools/`（打包和诊断脚本），`tests/`。

## 第三方软件

Vitrine 使用了下面这些库。打包出的 exe 会包含它们，各自遵循自己的许可证：

| 库 | 许可证 |
|---|---|
| [PySide6](https://doc.qt.io/qtforpython-6/)（Qt for Python） | LGPL-3.0（或 GPL-2.0 / GPL-3.0） |
| [opencv-python-headless](https://github.com/opencv/opencv-python) | Apache-2.0 |
| [NumPy](https://numpy.org/) | BSD-3-Clause |
| [comtypes](https://github.com/enthought/comtypes) | MIT |
| [pywin32](https://github.com/mhammond/pywin32) | PSF |
| [Pillow](https://python-pillow.org/) | MIT-CMU |
| [imageio](https://imageio.readthedocs.io/) | BSD-2-Clause |

打包用 [PyInstaller](https://pyinstaller.org/)（GPL-2.0，附带允许分发打包结果的例外条款），测试用 [pytest](https://pytest.org/)（MIT）。文字使用 Windows 自带字体（Segoe UI、微软雅黑）绘制，仓库里不含字体文件。

## 许可证

Vitrine 以 [MIT 许可证](LICENSE) 发布。上面列出的第三方库仍遵循各自的许可证。
