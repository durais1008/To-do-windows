# Apple Glass Desktop Todo · 桌面磨砂待办浮窗

> 一款专为 Windows 10 / Windows 11（完整适配 **Win11 24H2 / 25H2** 桌面层级）打造的 **Apple 磨砂玻璃美学**桌面悬浮待办小工具。支持自由调节透明度与圆角、自动时间戳记录、SQLite 归档复盘、自定义 Apple 风格日历，以及「置顶 / 图标上方 / 图标下方（壁纸层）」三种桌面层级自由切换。

---

## 特性亮点

- **Apple 磨砂玻璃 UI + Windows 原生窗口按钮**
  - 提供**浅色毛玻璃 / 深色暗夜**双主题，支持 **25%–100% 透明度**与 **8px–32px 圆角弧度**实时调节，并可选 Windows 11 背景模糊。
  - 标题栏右上角采用矢量绘制的 **Windows 11 通用窗口按钮**（最小化到托盘 `─` / 折叠与展开 `□` / 关闭退出 `✕`）。
  - 全套丝滑过渡动效：矢量旋转下拉菜单、标签页水平滑动淡入切换、迷你条平滑折叠缩放、弹性打勾动画与行内操作渐显。
- **高效待办记录与自动时间戳**
  - 回车即录入，自动记录精确到秒的**创建时间**；勾选完成后自动记录**完成时间**并统计**耗时**。
  - 支持双击行内改字、分类（工作 / 学习 / 生活 / 灵感）、优先级色标（普通 / 重要 / 紧急）与备注说明。
- **SQLite 本地归档与随时复盘**
  - 所有待办、归档记录、每日复盘心得与个人配置均持久化于本地 `data/todo_archive.db`（WAL 模式），无需联网、隐私可控。
  - 内置**归档复盘页**与**独立大屏复盘中心**：提供总记录、完成率、平均耗时 KPI 卡片、按天分组时间线、复盘心得笔记与 **Markdown 报告一键导出**。
  - 内置全新自绘 **Apple 风格日历**：支持平滑翻月动画、多状态色点标记（待办 / 已完成 / 含复盘笔记）与悬停统计提示。
- **三种桌面层级（兼容 Win11 24H2 / 25H2）**
  - **窗口置顶**：始终悬浮在所有应用窗口上方。
  - **非置顶 · 浮于桌面图标上方**：日常被其他窗口遮挡，按 `Win + D` 显示桌面时仍保持在图标上方。
  - **非置顶 · 浮于桌面图标下方（壁纸层）**：通过独立 `LWA_ALPHA` 分层镜像嵌入 `Progman → SHELLDLL_DefView` 之下、壁纸之上，避免 Win11 24H2/25H2 透明窗口消失或残影问题；按全局快捷键 **`Ctrl + Alt + T`** 或点击系统托盘即可随时切回顶层编辑。
- **双模式自由缩放与独立 EXE 分发**
  - 支持直接**拖拉四边与四角**八方向缩放，或在设置中精确输入宽高 / 选择预设尺寸。
  - 内置 PyInstaller 打包脚本，一键构建免 Python 环境的单文件 `.exe`。

---

## 技术栈与目录结构

- **核心技术**：Python 3.10+ · PyQt6 · SQLite3 (WAL) · Win32 API (`ctypes`) · PyInstaller

```text
├── main.py                       # 应用入口（DPI 感知、单实例锁、冻结 EXE 路径适配）
├── build_exe.py                  # 多分辨率图标生成与单文件 EXE 打包脚本
├── src/
│   ├── models.py                 # 数据模型（待办、复盘笔记、应用设置）
│   ├── database.py               # SQLite 持久化、归档、复盘统计与 Markdown 导出
│   ├── win32_layer.py            # Win10/Win11 24H2-25H2 桌面层级、DWM 模糊、全局热键、开机自启
│   ├── theme.py                  # Apple 浅色/深色玻璃设计令牌与 QSS
│   ├── main_window.py            # 主悬浮窗、系统托盘与独立桌面镜像同步
│   └── widgets/
│       ├── custom_controls.py    # 动画下拉框、分段切换器、弹性开关、滑动页、Windows 按钮
│       ├── apple_calendar.py     # 自绘 Apple 风格复盘日历（色点提示 + 翻月动画）
│       ├── todo_row.py           # 待办卡片与详情编辑弹窗
│       ├── review_panel.py       # 归档复盘面板与独立复盘中心窗口
│       └── settings_panel.py     # 偏好设置面板与独立设置窗口
└── tests/
    └── test_core.py              # 数据库逻辑与 Win11 桌面层级像素级实机验证测试
```

---

## 快速开始

### 方式一：直接运行独立 EXE（推荐）
前往本仓库 **Releases** 下载 `桌面待办浮窗.exe`（或本地构建），双击即可运行，无需安装 Python。数据库会自动保存在同目录 `data/todo_archive.db`。

### 方式二：源码运行
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python main.py
```
也可直接双击 `启动待办浮窗.vbs` 实现无黑框静默启动。

### 自行打包单文件 EXE
```powershell
.\.venv\Scripts\python build_exe.py
```

### 运行测试
```powershell
.\.venv\Scripts\python tests\test_core.py
```

---

## 致谢与参考项目

本项目在架构分层、桌面毛玻璃美学与 Windows 桌面底层嵌入方案上参考了以下开源项目：
- [alanfloyd-dev/desktop-todo-widget](https://github.com/alanfloyd-dev/desktop-todo-widget)
- [rpvvn/Easy-TodoList](https://github.com/rpvvn/Easy-TodoList)
- [CEQ151/MyTime](https://github.com/CEQ151/MyTime)
- [cloneselfish-wq/DesktopTodo](https://github.com/cloneselfish-wq/DesktopTodo)
- [lively-community/lively](https://github.com/lively-community/lively)
- [zhiyiYo/PyQt-Frameless-Window](https://github.com/zhiyiYo/PyQt-Frameless-Window)
