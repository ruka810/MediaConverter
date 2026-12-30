# MediaConverter · 音视频格式转换器

当前版本：**v0.1.2**

基于 **Python + PySide6 + FFmpeg** 的 Windows 桌面音视频/图片格式转换与处理工具。界面采用深/浅双主题与 Photoshop 风格可拖动分区，覆盖常用格式互转、无损音频导出、峰值检测与音量调整、视频换轨（自动波形同步）、音视频混流、合并、视频转 GIF、视频截帧等常用功能。

![格式转换（深色）](docs/screenshots/convert.png)
![格式转换（浅色）](docs/screenshots/convert_light.png)
![音频导出与换轨](docs/screenshots/audio.png)
![合并与混流](docs/screenshots/merge.png)

## 功能特性

### 格式转换

支持 **49 种输出格式**，页面中为视频 / 音频 / 图片各提供 **一个可搜索的下拉框**（可直接输入格式名过滤，也可展开列表选择）：

- **视频（18）**：MP4、MKV、MOV、AVI、WEBM、FLV、WMV、TS、M4V、3GP、MPG、GIF、M2TS、MTS、VOB、OGV、ASF、MPEG
- **音频（16）**：MP3、WAV、OGG、OPUS、FLAC、M4A、WMA、AIFF、AAC、AC3、EAC3、MP2、MKA、ALAC、WV、CAF（从视频直接选择音频格式即可**提取音轨**）
- **图片（15）**：JPG、PNG、WEBP、BMP、TIFF、ICO、GIF 单帧、TGA、PPM、PGM、PBM、PCX、ICNS、PDF、DDS

支持音视频/图片批量队列转换；不合法组合（如图片转视频）会给出中文提示。

**参数自定义：**

| 类别 | 内容 |
| --- | --- |
| 视频 | 编码器（H.264 / H.265 / VP9 / AV1 / MPEG-4 / Theora / 不重新编码）、分辨率（原始 / 4K / 2K / 1080p / 720p / 480p / 自定义 + 保持宽高比）、帧率、质量模式（CRF / 目标码率 / 目标体积）、编码速度（ultrafast～veryslow）、硬件加速 |
| 音频 | 编码器、码率（64～320 或自定义）、采样率（8k～192k 或原始）、声道、**位深（16/24 bit）**、**高级重采样**（`filter_size` / `phase_shift` / `cutoff` / 抖动方式，可恢复默认）、音量增益 dB、响度标准化（Loudnorm）、淡入/淡出 |
| 画面与声音处理 | 默认折叠：剪辑起止时间（`HH:MM:SS` 或秒数）、变速（0.25x～4x）、旋转 90/180/270°、水平/垂直翻转、画面裁剪（宽高与起点）、去除音轨 |
| 水印 | 文字水印（内容/字号/颜色/透明度/位置）或图片水印（宽度占比/透明度/位置），基于 Pillow 渲染，不依赖 FFmpeg drawtext |
| 字幕 | 嵌入软字幕（MP4/MOV 为 `mov_text`，MKV 为拷贝）或烧录到画面（需要 FFmpeg 带 libass，缺失时自动禁用并提示） |
| 输出设置 | 与源文件同目录 / 自定义目录；同名文件自动重命名 / 覆盖（临时文件原子替换）/ 跳过 |
| 压缩 | 质量模式选「目标体积」，自动按目标 MB 计算视频码率（无损音频会自动改为 AAC 128k 并提示） |

> 位深与高级重采样在无损音频编码（FLAC / WAV / AIFF / ALAC / WavPack，含视频容器内的无损音轨）时启用：使用高精度 `aresample`（`osf=s16/s32:output_sample_bits:…:dither_method:…`）、FLAC `compression_level 8`、24bit 输出 `pcm_s24le` / `pcm_s24be` 等；有损编码时自动置灰并提示不生效。

**界面与交互：**

- **Photoshop 风格可拖动分区**：左侧上方为文件区（拖拽区、工具条、队列下拉列表、队列表格），左侧下方为「转换预设 + 输出格式 + 输出设置」，右侧为「视频参数 / 音频参数 / 画面与声音处理 / 水印 / 字幕」。**拖动中间竖向分隔条调整左右宽度，拖动左侧横向分隔条调整文件区与设置区高度**。
- **文件队列下拉列表**：文件区保持紧凑，工具条下方提供「文件队列（N）」下拉框，文件多时可展开选择并定位到对应表格行。
- **批量队列**：显示类型图标、时长/分辨率/大小、目标格式、状态、进度条、速度与剩余时间；支持多选、右键菜单（文件信息 / 打开输出位置 / 移除）、双击查看 ffprobe 详情；支持取消全部并清理半成品。
- **预设**：内置 14 个常用预设（视频通用/高质量/小体积/兼容性最佳/无损封装/手机 720p、音频 MP3/播客/FLAC/OGG/OPUS、图片 JPG/WEBP/PNG），支持保存/删除用户预设。
- **滚轮保护**：下拉框、数值框、滑块均忽略鼠标滚轮，滚动页面时不会误改选项或数值。
- **窗口记忆**：关闭时保存窗口尺寸/位置（含最大化状态），下次启动恢复为上次关闭时的大小；首次启动默认 1480×880。
- **快捷键**：`Ctrl+O` 添加文件、`Ctrl+Enter` 开始转换、`Delete` 移除选中。

### 音频导出与换轨

针对高精度无损音频导出与「用新音频替换视频音轨」的工作流：

- **规格预设**：`CD (44.1kHz/16bit)`、`CD+ (44.1kHz/24bit)`、`视频无损 (48kHz/24bit)`、`Hi-Res 96 (96kHz/24bit)`、`Hi-Res 192 (192kHz/24bit)`、`自定义 (8000–192000 Hz，16/24 bit)`，并提示升采样说明及 B 站 Hi-Res 门槛。
- **高级重采样**：`filter_size`（4–512，默认 128）、`phase_shift`（0–16，默认 12）、`cutoff`（0–1，默认 0.97）、抖动方式（三角抖动 / 高通三角抖动 / 关闭）。
- **峰值与音量检查**：按目标采样率用 `ebur128=peak=sample+true` 测量采样峰值（dBFS）、真峰值（dBTP）及综合响度（LUFS），按「留 1 dB 余量」给出建议降低 dB；音量处理支持「保持音量 / 应用建议增益 / 手动输入增益（−60～+24 dB）」。
- **替换视频音轨**：画面流直接复制（不重编码），封装新的 FLAC 音轨为 MKV；保留原视频字幕（`mov_text` 自动转 SRT）、附件、元数据和章节，新音轨设为默认；可同时保存独立 FLAC。
- **同步与时间线**：音频偏移（毫秒，正=延迟、负=提前）；自动波形同步比对（纯 Python FFT，无需 NumPy，搜索约 ±10 秒，多处匹配校验一致性）并给出建议偏移，可一键应用；音轨长度可选「保留完整音轨 / 裁到画面结束」，并实时提示换轨后音频与画面时长差。
- **成品校验**：导出后自动检查音轨编码/采样率/位深/声道与选项一致、画面流未变化，并对成品音轨做完整解码校验；失败/取消时清理半成品。
- **输出命名**：`{源音频名}_{采样率}kHz_{位深}bit.flac/.wav`、换轨输出 `{视频名}_{采样率}kHz_{位深}bit.mkv`；支持自动重命名 / 覆盖 / 跳过同名文件。

### 合并与混流

次级页面切换，默认选中并排在最前的「音视频混流」：

- **音视频混流**：视频画面直接复制不重新编码 + 外部音频按所选编码重新编码；视频原声会被替换（不混合）；**成品时长以画面为准**——音频比画面长时自动裁到画面结束（不会留下黑画面/多余音频），音频比画面短时画面保持完整、后段静音。
- **视频合并**：无损拼接（要求编码一致）或统一重新编码（以首个文件分辨率为基准）；列表支持拖拽或上移/下移排序。
- **音频合并**：按列表顺序拼接为一段音频，视频文件会自动提取其中的音轨。

### 其他功能

- **视频转 GIF**：起始时间、持续时长、帧率（5～30）、宽度（原始/240/320/480/640/自定义）、是否无限循环，支持批量。
- **视频截帧**：支持单个或多个时间点（逗号分隔），输出 PNG/JPG（JPG 质量可调），批量视频 × 时间点逐一生成。

### 设置与硬件加速

- FFmpeg / FFprobe 路径自动检测与手动指定；硬件编码器（NVENC / AMF / QSV）检测；深/浅色主题；同时转换任务数（1/2）；队列完成后的动作（无 / 打开输出目录 / 弹窗提示）。
- 勾选「启用硬件加速」后仅对 H.264 / H.265 生效；若硬件编码运行失败会自动回退软件编码重试。

## 快速开始

**环境要求：**

- Windows 10 / 11
- Python 3.12 或更新版本（已在 Python 3.14 上验证）
- FFmpeg + FFprobe（推荐 full build；如需字幕烧录需带 libass）
- 首次安装依赖时需要联网

**启动方式：**

1. 获取源码（`git clone` 或下载 ZIP 解压）。
2. 双击 `start.bat`：脚本会自动查找 Python（`PYTHON_EXE` 环境变量 → `py -3` 启动器 → `PATH` 中的 python → `%LOCALAPPDATA%\Programs\Python\Python3*` → `C:\Python3*`），创建 `.venv` 并安装 `PySide6-Essentials`、`Pillow`，随后启动界面。
3. 如需在控制台查看日志/报错，使用 `start_debug.bat`。
4. Python 不在自动查找路径时，可先设置环境变量再运行：

   ```bat
   set PYTHON_EXE=<你的 python.exe 路径>
   start.bat
   ```

也可以手动准备环境：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m app.main
```

**FFmpeg 配置：**

程序按以下顺序自动定位 FFmpeg / FFprobe：

1. 「设置」页保存的路径（`data/settings.json`）
2. 项目内 `tools\ffmpeg\bin\`
3. 常见安装目录：`C:\Program Files\ffmpeg\bin`、`C:\Program Files (x86)\ffmpeg\bin`、`C:\ffmpeg\bin`
4. 系统 `PATH`

找不到时可在「设置」页手动选择 `ffmpeg.exe`，或点击「重新检测」。若想把运行所需的 FFmpeg 随项目一起分发，可把 `ffmpeg.exe` 与 `ffprobe.exe` 放入 `tools\ffmpeg\bin\`。

## 目录结构

```
MediaConverter/
├─ start.bat / start_debug.bat     # 一键启动 / 控制台调试启动（自动查找 Python 并检查 .venv）
├─ pack_for_share.bat              # 生成只含源码的 MediaConverter-Source.zip 用于分享
├─ requirements.txt                # PySide6-Essentials、Pillow
├─ docs/screenshots/               # README 使用的界面截图
├─ app/
│  ├─ main.py                      # 入口、主窗口、导航、主题、窗口几何记忆
│  ├─ models.py                    # ConvertOptions / MediaInfo / Job 等数据模型
│  ├─ formats.py                   # 格式与编码器注册表（49 种输出格式）
│  ├─ ffmpeg_tools.py              # 定位、probe、编码器/滤镜探测、带进度执行与取消
│  ├─ command_builder.py           # 纯函数：参数 → FFmpeg 命令（转换/合并/混流/GIF/截帧）
│  ├─ audio_tools.py               # 无损音频导出、峰值测量、波形同步（纯 Python FFT）、换轨命令与校验
│  ├─ image_convert.py             # Pillow 图片转换、文字水印渲染
│  ├─ tasks.py                     # ConvertJobWorker / QueueController / PlanRunController / AudioExportWorker
│  ├─ presets.py / settings_store.py
│  ├─ theme.py / icons.py          # QSS 深/浅色主题、SVG 染色渲染
│  ├─ assets/icons/*.svg
│  └─ widgets/                     # 各页面与控件（convert_page / param_panel / audio_export_page / merge_page / other_page / gif_page / frame_page / settings_page ...）
├─ data/                           # 运行时生成：settings.json、presets.json（已忽略提交）
└─ tests/
   ├─ make_samples.py              # 用 FFmpeg lavfi + Pillow 生成测试样本
   ├─ smoke_test.py                # 无界面核心逻辑测试（90 项）
   └─ gui_smoke.py                 # GUI 端到端测试 + 截图（61 项）
```

## 测试

在项目目录下用虚拟环境 Python 运行：

```powershell
.venv\Scripts\python.exe tests\smoke_test.py   # 核心转换逻辑：90 项断言
.venv\Scripts\python.exe tests\gui_smoke.py    # 启动窗口、切换页面、真实执行转换并截图
```

- `smoke_test.py` 覆盖：格式互转与参数校验（mkv→mp4、wav→mp3、mp3→ogg、无损封装等）、剪辑/变速/旋转、目标体积压缩、视频→GIF、截帧、视频合并（copy/重编码）、音频合并、音视频混流（含音频比画面长时裁到画面结束、比画面短时保留完整画面）、水印、软字幕/字幕烧录、图片转换、全部 23 种扩展格式、转换页无损音频高级选项（96kHz/24bit FLAC 自定义重采样、44.1kHz/24bit WAV、MKV + FLAC 音轨）、同名策略、预设与设置持久化、运行中取消；以及音频导出与换轨：峰值测量与建议增益、96kHz/24bit FLAC / 44.1kHz/16bit WAV 导出、增益后不削波、视频换轨（画面/字幕保留 + FLAC 新音轨 + 独立 FLAC）、±500ms 偏移与裁到画面结束、成品规格与解码校验、纯 Python 波形自动同步（+500ms）。
- `gui_smoke.py` 覆盖：五个主导航页面与次级页面渲染截图、深/浅主题切换、滚轮不误改下拉/数值框、左右/上下可拖动分隔条、输出格式与输出设置位于左侧分区、画面与声音处理默认折叠、音视频图片三个格式搜索框、队列下拉列表、位深/高级重采样随无损/有损编码启用或禁用、格式选择联动等待任务、扩展格式选择、真实转换（视频→MP4、图片→JPG、视频→GIF、视频截帧、视频合并）、音频页峰值检查与无损 FLAC 导出、替换视频音轨（自动同步检查、MKV 成品与独立 FLAC）、合并页默认音视频混流、下次启动恢复上次关闭时的窗口大小。

测试生成的样本、输出和截图都在 `tests/tmp/` 下，已加入 `.gitignore`，可随时删除。

## 数据文件

- `data/settings.json`：主题、并发数、完成后动作、FFmpeg 路径、硬件编码器检测结果、上次关闭时的窗口位置/尺寸（`window_geometry`、`window_size`）。
- `data/presets.json`：用户保存的转换预设。
- `temp/`：转换过程中的临时水印图、合并 concat 列表等，任务结束自动清理。

以上目录均在 `.gitignore` 中，不会提交到版本库。

## 常见问题

- **启动无反应/闪退**：用 `start_debug.bat` 启动查看控制台报错；多数是依赖未安装完整或 FFmpeg 路径缺失。
- **提示未找到 FFmpeg**：到「设置」页手动选择 `ffmpeg.exe` 或点击「重新检测」。
- **字幕烧录选项不可用**：当前 FFmpeg 未包含 libass，请改用「嵌入为软字幕」（MP4/MOV/MKV）或更换 full build。
- **硬件加速选项置灰或失效**：未检测到 GPU 编码器时将使用软件编码；运行失败会自动回退。
- **想恢复默认窗口大小**：关闭程序后删除 `data/settings.json` 中的 `window_geometry`、`window_size` 字段（或删除整个 `data/` 目录）。
- **依赖损坏 / 更换 Python 版本**：删除 `.venv` 后重新运行 `start.bat`，会按 `requirements.txt` 自动重建。
- **分享源码**：运行 `pack_for_share.bat` 生成 `MediaConverter-Source.zip`（自动排除 `.venv`、`data`、`temp`、`tests/tmp` 与缓存），对方解压后安装 Python 3.12+ 与 FFmpeg，再双击 `start.bat` 即可。

## 已知限制

- 不支持暂停/恢复（FFmpeg 进程暂停在 Windows 上不可靠），仅支持取消并清理半成品。
- 「统一重新编码」视频合并要求每个文件都带音轨（无音轨文件请使用无损拼接模式）。
- 图片转换质量固定为 85（JPG / WEBP），暂未在界面开放质量滑块。
- 转换页目标选 GIF 时使用默认 480 宽 / 12fps；需要自定义请使用「其他功能 → 视频转 GIF」。
- 自动波形同步分析使用纯 Python FFT（1 kHz 单声道 + 2 秒窗口，搜索约 ±10 秒），无需 NumPy；若新音频与原视频音轨差异过大或视频剪过/变速，会提示改为手动填写偏移。
- 「音频导出与换轨」默认保存到源文件同目录（可在页面中改为自定义目录）。
- 当前以源码 + 启动脚本方式交付，未打包为单文件 exe。
