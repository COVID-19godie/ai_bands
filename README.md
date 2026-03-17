# Auto-DAW

一个基于 `PyQt6 + MIDIUtil + FluidSynth + pygame` 的桌面智能编曲原型。

当前项目已经具备这些能力：

- 章节式 DSL 乐谱输入
- 多轨 MIDI 编曲导出
- WAV / FLAC / MP3 音频导出
- GUI 内直接试听
- 多 stem 频谱分析预览
- 外部 MIDI 导入并回填为可编辑代码谱
- 歌词与章节联动显示、点击跳转

## 运行环境

建议环境：

- Windows
- Python 3.10+
- 已安装 `FluidSynth`
- 已准备可用的 `.sf2` 音色库
- 已安装 `ffmpeg`

项目当前依赖的关键 Python 库包括：

- `PyQt6`
- `pygame`
- `mido`
- `numpy`
- `MIDIUtil`

如果本机还没装这些库，可以手动安装：

```bash
pip install PyQt6 pygame mido numpy MIDIUtil
```

## 目录说明

核心文件：

- [main_gui.py](./main_gui.py)
  - 桌面 GUI 主入口
- [midi_exporter.py](./midi_exporter.py)
  - DSL 解析、MIDI 导出、音频渲染、频谱缓存、MIDI 导入
- [assets](./assets)
  - 图标资源

运行时目录：

- `exports/`
  - 导出的 `.mid / .wav / .flac / .mp3`
- `analysis_cache/`
  - 频谱分析缓存
- `logs/`
  - 渲染错误日志

本地工具与音源：

- `tools/ffmpeg/`
- `soundfonts/`

## 快速启动

直接运行 GUI：

```bash
python main_gui.py
```

启动后你可以：

- 在左侧编辑 DSL 乐谱
- 点击 `仅导出 MIDI`
- 点击 `导出音频`
- 点击 `生成并试听`
- 导入外部 MIDI 转回代码谱

## DSL 2.1 简介

当前默认输入格式是章节式 DSL。

示例：

```text
@key=D
@mode=major
@meter=4/4
@tempo=76
@style=抒情古风 (Traditional)
@main=长笛
@validation=lenient

# Intro 自由发挥
| REST:4 |
| REST:4 |

# A1 十年生死两茫茫
| A4:1[十] {D5:0.5 E5:0.5}[年] F#5:2[生|死] |
| E5:1[两] D5:1[茫] D5:2[茫] |
```

### 支持的基本写法

- 头部元信息
  - `@key=`
  - `@mode=`
  - `@meter=`
  - `@tempo=`
  - `@style=`
  - `@main=`
  - `@validation=`
- 章节头
  - `# A1 主歌`
- 单音单字
  - `A4:1[十]`
- 单音多字
  - `F#5:2[生|死]`
- 多音一字
  - `{D5:0.5 E5:0.5}[年]`
- 休止符
  - `REST:1`
- 注释
  - `// 这是注释`

### 宽松与严格校验

默认：

```text
@validation=lenient
```

含义：

- 小节超拍或缺拍时不会直接阻止导出
- 系统会自动重分小节

如果你想强制按拍号严格检查：

```text
@validation=strict
```

## 导出行为

### 仅导出 MIDI

点击 `仅导出 MIDI` 后会弹出保存对话框，你可以自己选择导出目录和文件名。

### 导出音频

点击 `导出音频` 后也会弹出保存对话框。

程序会以你选择的基础文件名导出：

- `.mid`
- `.wav`
- `.flac`
- `.mp3`

### 生成并试听

点击 `生成并试听` 时：

- 会先生成新的时间戳输出文件
- 再渲染为音频
- 然后直接在 GUI 内播放

为了避免路径兼容问题，内部真实导出文件名会尽量使用 ASCII 安全命名。

## MIDI 导入

支持导入外部 `.mid / .midi` 文件。

当前流程：

- 读取 MIDI
- 分析轨道
- 提取主旋律
- 回填为当前 DSL 格式

适合做：

- 旧 MIDI 乐谱回收再编辑
- 快速把现成旋律转成 DSL

## 频谱与联动

当前 GUI 支持：

- 主旋律 / 和声 / 副乐器 / 贝斯 / 鼓组 / 总混 的频谱观察
- 当前章节显示
- 当前歌词高亮
- 点击歌词跳到对应位置
- 点击章节跳到该段

## 常见问题

### 1. 点击生成时没有声音

优先检查：

- `FluidSynth` 是否可用
- `ffmpeg` 是否可用
- `soundfonts/GeneralUserGS.sf2` 是否存在

如果渲染失败，详细信息会写到：

```text
logs/render_errors.log
```

### 2. 歌词高亮不同步

目前歌词同步依赖 DSL 中的音符事件与歌词绑定。

建议：

- 尽量用内联歌词写法，例如 `A4:1[十]`
- 多音一字用 `{...}[字]`
- 一音多字用 `F#5:2[生|死]`

### 3. 导出文件太多

运行时生成物都在：

- `exports/`
- `analysis_cache/`

这些目录已经在 `.gitignore` 中忽略，不会污染 Git 仓库。

## Git

项目已经初始化 Git，并且 `.gitignore` 已屏蔽这些内容：

- `exports/`
- `analysis_cache/`
- `analysis_cache_test/`
- `__pycache__/`
- `logs/`
- 各类生成的音频 / MIDI 文件
- 本地工具压缩包与大体积音源文件

## 当前状态说明

这是一个持续迭代中的桌面原型，不是最终版 DAW。

当前重点在：

- 输入 DSL 的稳定性
- 音频渲染链路稳定性
- 歌词同步与章节联动
- 多轨频谱可视化

如果你继续扩展，下一步通常会做这些方向：

- 更强的歌词时间同步
- 更丰富的风格包与副乐器
- 更稳定的 MusicXML / 五线谱导出
- 项目打包发布

