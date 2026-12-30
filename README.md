# MediaConverter · 音视频格式转换器

当前版本：**v0.2.1**

基于 **Python + PySide6 + FFmpeg** 的 Windows 桌面音视频/图片格式转换与处理工具。界面采用深/浅双主题与 Photoshop 风格可拖动分区，覆盖常用格式互转、无损音频导出、峰值检测与音量调整、视频换轨（自动波形同步）、音视频混流、视频裁剪（画面预览 + 时间轴）、音频裁剪（波形 + 选区静音 + 试听）、视频转 GIF、视频截帧等常用功能。

![格式转换（深色）](docs/screenshots/convert.png)
![格式转换（浅色）](docs/screenshots/convert_light.png)
![音频导出与换轨](docs/screenshots/audio.png)
![音视频混流](docs/screenshots/merge.png)
![视频裁剪](docs/screenshots/video_trim.png)
![音频裁剪](docs/screenshots/audio_trim.png)

## 功能特性

### 格式转换

支持 **49 种输出格式**，页面中为视频 / 音频 / 图片各提供 **一个点击展开的下拉选择框**（点击后展开列表，单击选择；无需手动输入）：

- **视频（18）**：MP4、MKV、MOV、AVI、WEBM、FLV、WMV、TS、M4V、3GP、MPG、GIF、M2TS、MTS、VOB、OGV、ASF、MPEG
- **音频（16）**：MP3、WAV、OGG、OPUS、FLAC、M4A、WMA、AIFF、AAC、AC3、EAC3、MP2、MKA、ALAC、WV、CAF（从视频直接选择音频格式即可**提取音轨**）
- **图片（15）**：JPG、PNG、WEBP、BMP、TIFF、ICO、GIF 单帧、TGA、PPM、PGM、PBM、PCX、ICNS、PDF、DDS

支持音视频/图片批量队列转换；不合法组合（如图片转视频）会给出中文提示。

**参数自定义：**

| 类别 | 内容 |
| --- | --- |
| 视频 | 编码器（H.264 / H.265 / VP9 / AV1 / MPEG-4 / Theora / 不重新编码）、分辨率（原始 / 4K / 2K / 1080p / 720p / 480p / 自定义 + 保持宽高比）、帧率、质量模式（CRF / 目标码率 / 目标体积）、编码速度（ultrafast～veryslow）、硬件加速 |
| 音频 | 编码器、码率（64～320 或自定义）、采样率（8k～192k 或原始）、声道、**位深（16/24 bit）**、**高级重采样**（`filter_size` / `phase_shift` / `cutoff` / 抖动方式，可恢复默认）、音量增益 dB、响度标准化（Loudnorm）、淡入/淡出 |
| 画面与声音处理 | 默认折叠：剪辑起止时间（`HH:MM:SS` 或秒数）、变速（0.25x～4x）、旋转 90/180/270°、水平/垂直翻转、画面裁剪（宽高与起点）、去除音轨；图片目标下支持旋转/翻转/裁剪 |
| 图片 | **图片质量（1–100%，JPG/WEBP/PDF）**、**图片尺寸（原始 / 自定义宽高 + 保持比例）** |

> 位深与高级重采样在无损音频编码（FLAC / WAV / AIFF / ALAC / WavPack，含视频容器内的无损音轨）时启用：使用高精度 `aresample`（`osf=s16/s32:output_sample_bits:…:dither_method:…`）、FLAC `compression_level 8`、24bit 输出 `pcm_s24le` / `pcm_s24be` 等；有损编码时自动置灰并提示不生效。

| 类别 | 内容 |
| --- | --- |
| 水印 | 文字水印（内容/字号/颜色/透明度/位置）或图片水印（宽度占比/透明度/位置），基于 Pillow 渲染，不依赖 FFmpeg drawtext |
| 字幕 | 嵌入软字幕（MP4/MOV 为 `mov_text`，MKV 为拷贝）或烧录到画面（需要 FFmpeg 带 libass，缺失时自动禁用并提示） |
| 输出设置 | 与源文件同目录 / 自定义目录；同名文件自动重命名 / 覆盖（临时文件原子替换）/ 跳过 |
| 压缩 | 质量模式选「目标体积」，自动按目标 MB 计算视频码率（无损音频会自动改为 AAC 128k 并提示） |

### 混流与裁剪

次级页面切换，分为「音视频混流」「视频裁剪」「音频裁剪」三个页面（原视频合并 / 音频合并已移除）：

- **音视频混流（默认置前）**：
  - 输出格式覆盖全部 17 种视频容器（不含 GIF）；画面编码与目标容器兼容时直接复制，不兼容时自动按该格式默认编码重新编码。
  - 音频编码下拉随输出格式动态变化（自动 / 各容器支持的编码 / 不重新编码）。
  - 右侧可调参数：音频码率、采样率、声道、位深（无损编码时）、音量增益、响度标准化、淡入/淡出、音频偏移（毫秒，正=延迟、负=提前）、音轨长度（裁到画面结束 / 保留完整音轨）、保留原视频字幕/附件/元数据、同名文件策略、输出目录与文件名。
  - 视频原声会被替换（不混合）；选「裁到画面结束」时成品时长以画面为准——音频比画面长时自动裁到画面结束（不留黑画面尾巴），比画面短时画面保持完整、后段静音。
  - **分离音视频**：勾选「分离音视频」后不使用音频源，而是把视频源拆成独立文件，保存内容可选「只保存视频（无声画面）」「只保存音频（提取音轨）」「音视频都保存（各自独立文件）」；视频文件按所选输出格式处理（容器兼容直接复制画面，不兼容自动重编码，不含音轨），音频文件按「分离音频格式」（16 种音频格式）+ 码率/采样率/声道/位深导出，文件名自动追加 `_video` / `_audio` 后缀（如 `split_video.mp4`、`split_audio.mp3`）。分离模式下音频源与音量/响度/偏移/裁尾/保留字幕等混流选项会自动禁用。
- **视频裁剪 / 音频裁剪（统一剪辑软件操作逻辑）**：
  - **直接播放/停止**：按 **空格** 或点击「播放/停止」按钮即可播放当前裁剪片段；视频裁剪在界面预览区实时刷新画面并同步播放声音（画面帧 + 音频实时流），音频裁剪实时应用当前裁剪与静音并直接出声；按空格或停止按钮立即停止。
  - **Ctrl+滚轮精细选择**：两个页面都支持 **Ctrl+滚轮缩放时间轴/波形**（以鼠标位置为中心放大/缩小，最小可到 0.15 秒级视图），**普通滚轮平移视图**，**双击重置缩放**；播放时若播放头超出视图会自动跟随。
  - **统一时间轴操作**：点击/拖动时间轴移动播放头；拖动起点/终点圆点或直接修改毫秒级起止时间（`DoubleSpinBox` 精确到 0.001 s）；支持「设为起点 / 设为终点」。
  - **视频裁剪**：画面预览区 + 可拖动时间轴，输出 17 种视频格式与画质档位（高质量 CRF18 / 平衡 CRF23 / 小体积 CRF28）；重新编码保证精确到帧。
  - **音频裁剪**：波形预览 + 可拖动裁剪起止手柄；在波形上拖拽可选择区域，「裁剪为选区」设为裁剪范围、「静音选区」把选区置为静音（可叠加多个红色静音区间，支持撤销/清除）；输出支持全部 16 种音频格式与码率/采样率/声道/位深。

### 音频导出与换轨

针对高精度无损音频导出与「用新音频替换视频音轨」的工作流：

- **规格预设**：`CD (44.1kHz/16bit)`、`CD+ (44.1kHz/24bit)`、`视频无损 (48kHz/24bit)`、`Hi-Res 96`、`Hi-Res 192`、`自定义 (8000–192000 Hz，16/24 bit)`，并提示升采样说明及 B 站 Hi-Res 门槛。
- **高级重采样**：`filter_size`、`phase_shift`、`cutoff`、抖动方式，可恢复默认。
- **峰值与音量检查**：按目标采样率测量采样峰值（dBFS）、真峰值（dBTP）与综合响度（LUFS），按「留 1 dB 余量」给出建议降低 dB；支持保持音量 / 应用建议增益 / 手动增益（−60～+24 dB）。
- **替换视频音轨**：画面流直接复制（不重编码），保留原字幕（`mov_text` 转 `srt` 或 MP4 下转 `mov_text`）、附件、元数据和章节；**换轨容器可选 MKV（FLAC 无损音轨）或 MP4（ALAC 无损音轨）**，MKV 下可同时保存独立 FLAC。
- **同步与时间线**：毫秒偏移、纯 Python FFT 自动波形同步（±10 秒，无需 NumPy）、音轨长度（保留完整 / 裁到画面结束）、实时时长差提示。
- **成品校验与确认**：自动校验音轨编码/采样率/位深/声道与画面流，完整解码校验成品音轨；导出确认摘要可在页面关闭并记住设置。

### 其他功能

- **视频转 GIF**：起始时间、持续时长、帧率（5～30）、宽度（原始/240/320/480/640/自定义）、**调色板颜色数（16–256）**、**抖动方式**（高质量 sierra2_4a / 有序 bayer / 无抖动）、无限循环。
- **视频截帧**：单个或多个时间点（逗号分隔），输出 PNG/JPG（JPG 质量可调），支持文件名前缀与「预览首帧」弹窗，批量视频 × 时间点生成。

### 界面、队列与体验

- **Photoshop 风格可拖动分区**：左侧上方为文件区，左侧下方为「转换预设 + 输出格式 + 输出设置」，右侧为「视频参数 / 音频参数 / 画面与声音处理（默认折叠）/ 水印 / 字幕」；拖动分隔条调整大小，**布局比例与折叠状态会自动记忆**，设置页可恢复默认布局。
- **批量队列**：添加文件后后台解析媒体信息不卡界面；显示类型图标、时长/分辨率/大小、目标格式、状态、进度条、速度与剩余时间；支持多选、右键菜单（文件信息 / 打开输出位置 / 打开输出文件 / 单独设置输出格式 / 重试任务 / 查看日志 / 移除）、双击查看 ffprobe 详情、取消全部并清理半成品。
- **文件队列下拉列表**：工具条下方下拉框实时显示每个文件的状态与进度，文件多时可展开选择并定位到对应行；旁边提供「清空已完成」。
- **预设**：内置 18 个常用预设（视频通用/高质量/小体积/兼容性最佳/无损封装/手机 720p/WEBM、音频 MP3/播客/FLAC/OGG/OPUS/AAC/ALAC、图片 JPG/WEBP/PNG/GIF 单帧），支持保存/删除用户预设；设置页支持**用户预设导出/导入（JSON）**。
- **设置页**：FFmpeg/FFprobe 路径检测与手动指定、硬件编码器检测、深浅主题、同时转换任务数（1/2）、队列完成后动作、导出预设/导入预设、清理临时缓存、恢复默认界面布局、恢复默认设置。
- **滚轮保护**：下拉框、数值框、滑块均忽略鼠标滚轮，滚动页面时不会误改选项或数值；补充控件键盘焦点样式。
- **窗口记忆**：关闭时保存窗口尺寸/位置（含最大化状态），下次启动恢复为上次关闭时的大小；首次启动默认 1480×880。
- **快捷键**：`Ctrl+O` 添加文件、`Ctrl+Enter` 开始转换、`Delete` 移除选中。

## 快速开始

**环境要求：**

- Windows 10 / 11
- **FFmpeg + FFprobe**（推荐 full build；字幕烧录需要 libass，视频裁剪的「播放预览」需要同目录 ffplay）
- 源码运行需要 Python 3.12 或更新版本（已在 Python 3.14 上验证）

### 方式一：直接运行 MediaConverter.exe（推荐给普通用户）

GitHub Release 附件提供单文件 `MediaConverter.exe`（约 34 MB，内置 Python 运行时与 PySide6，无需安装 Python）：

1. 把 `MediaConverter.exe` 放到任意文件夹。
2. 确保系统已安装 FFmpeg（`C:\Program Files\ffmpeg\bin`、`PATH` 等）——或把 `ffmpeg.exe`、`ffprobe.exe`（以及可选的 `ffplay.exe`）放到 exe 同目录的 `tools\ffmpeg\bin\` 下。
3. 双击 `MediaConverter.exe` 即可使用；首次运行会在 exe 同目录创建 `data/` 与 `temp/`（若目录不可写则自动改用 `%LOCALAPPDATA%\MediaConverter`）。
4. exe 未内置 FFmpeg，如未识别可在「设置」页手动指定 `ffmpeg.exe`。

> 想自行重新打包 exe：在项目目录运行 `build_exe.bat`（会自动安装 PyInstaller 并生成 `dist\MediaConverter.exe`）。

### 方式二：源码运行（双击启动脚本）

1. 获取源码（`git clone` 或下载 Source ZIP 解压）。
2. 双击 `start.bat`：自动查找 Python（`PYTHON_EXE` 环境变量 → `py -3` 启动器 → `PATH` 中的 python → `%LOCALAPPDATA%\Programs\Python\Python3*` → `C:\Python3*`），创建 `.venv` 并安装 `PySide6-Essentials`、`Pillow`，随后启动界面。
3. 调试可用 `start_debug.bat`；Python 不在自动查找路径时可先 `set PYTHON_EXE=<你的 python.exe 路径>`。

也可以手动准备环境：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m app.main
```

**FFmpeg 配置：**

程序按以下顺序自动定位 FFmpeg / FFprobe：

1. 「设置」页保存的路径（`data/settings.json`）
2. exe 或项目内的 `tools\ffmpeg\bin\`
3. 常见安装目录：`C:\Program Files\ffmpeg\bin`、`C:\Program Files (x86)\ffmpeg\bin`、`C:\ffmpeg\bin`
4. 系统 `PATH`

找不到时可在「设置」页手动选择 `ffmpeg.exe`，或点击「重新检测」。

## 目录结构

```
MediaConverter/
├─ start.bat / start_debug.bat     # 一键启动 / 控制台调试启动（自动查找 Python 并检查 .venv）
├─ build_exe.bat                   # 使用 PyInstaller 构建 dist\MediaConverter.exe
├─ run_media_converter.py          # PyInstaller 打包入口脚本
├─ pack_for_share.bat              # 生成只含源码的 MediaConverter-Source.zip 用于分享
├─ requirements.txt                # PySide6-Essentials、Pillow
├─ LICENSE                         # MIT License
├─ CHANGELOG.md                    # 更新日志
├─ .github/workflows/tests.yml     # GitHub Actions 自动运行核心冒烟测试
├─ docs/screenshots/               # README 使用的界面截图
├─ app/
│  ├─ main.py                      # 入口、主窗口、导航、主题、窗口几何记忆
│  ├─ models.py                    # ConvertOptions / MediaInfo / Job 等数据模型
│  ├─ formats.py                   # 格式与编码器注册表（49 种输出格式、容器兼容表）
│  ├─ ffmpeg_tools.py              # 定位、probe、编码器/滤镜探测、带进度执行与取消
│  ├─ command_builder.py           # 纯函数：参数 → FFmpeg 命令（转换/合并/混流/GIF/截帧）
│  ├─ audio_tools.py               # 无损音频导出、峰值测量、波形同步、换轨命令与校验
│  ├─ trim_tools.py                # 视频裁剪计划/抽帧预览、音频波形/静音裁剪/试听、文件名清理
│  ├─ image_convert.py             # Pillow 图片转换（质量/缩放/旋转/翻转/裁剪）、文字水印
│  ├─ tasks.py                     # ConvertJobWorker / QueueController / ProbeWorker / AudioExportWorker 等
│  ├─ presets.py / settings_store.py
│  ├─ theme.py / icons.py          # QSS 深/浅色主题、SVG 染色渲染
│  ├─ assets/icons/*.svg + app.ico
│  └─ widgets/                     # 各页面与控件（convert_page / param_panel / audio_export_page / merge_page / trim_pages / other_page / gif_page / frame_page / settings_page ...）
├─ data/                           # 运行时生成：settings.json、presets.json（已忽略提交）
└─ tests/
   ├─ make_samples.py              # 用 FFmpeg lavfi + Pillow 生成测试样本
   ├─ smoke_test.py                # 无界面核心逻辑测试（112 项）
   └─ gui_smoke.py                 # GUI 端到端测试 + 截图（90 项）
```

## 测试

在项目目录下用虚拟环境 Python 运行：

```powershell
.venv\Scripts\python.exe tests\smoke_test.py   # 核心转换逻辑：112 项断言
.venv\Scripts\python.exe tests\gui_smoke.py    # 启动窗口、切换页面、真实执行转换并截图
```

- `smoke_test.py` 覆盖：格式互转与参数校验、剪辑/变速/旋转、目标体积压缩、视频→GIF（含调色板颜色数/抖动参数）、截帧与抽帧预览、视频合并/音频合并底层能力、音视频混流（含音频长/短时长规则、TS 复制、WEBM 自动重编码、字幕保留、采样率/声道/偏移/音量等增强参数、**分离音视频（仅视频无音轨 / 仅音频无画面）**）、水印、软字幕/烧录、图片转换（含质量/尺寸/旋转翻转/裁剪）、全部 23 种扩展格式、转换页无损音频高级选项、**视频裁剪计划与成品时长、音频波形包络、音频裁剪 + 选区静音（校验静音段 RMS 为 0）、试听预览 WAV、文件名清理**、同名策略、预设导入导出、音频导出与换轨（含 **MP4 + ALAC 24bit 换轨**）、自动波形同步、运行中取消。
- `gui_smoke.py` 覆盖：五个主导航页面与次级页面渲染截图、深/浅主题切换、滚轮防误触、分隔条拖动、输出格式/输出设置位于左侧分区、画面与声音处理默认折叠、音视频图片点击下拉格式框、后台探测与队列下拉状态、位深/高级重采样联动、图片质量/缩放/旋转生效、真实转换（视频→MP4、图片→JPG）、音频页峰值检查/无损 FLAC 导出/视频换轨、视频转 GIF、视频截帧、**视频裁剪（加载/Ctrl+滚轮缩放/空格播放停止/时间轴联动/导出时长校验）**、**音频裁剪（波形加载/Ctrl+滚轮缩放/空格试听停止/静音选区/裁剪为选区/导出校验）**、混流页默认置前与全格式联动、**分离音视频（三种保存内容/禁用音频源/视频无音轨与音频无画面产物校验）**、下次启动恢复上次关闭时的窗口大小。

测试生成的样本、输出和截图都在 `tests/tmp/` 下，已加入 `.gitignore`，可随时删除。

## 数据文件

- `data/settings.json`：主题、并发数、完成后动作、FFmpeg 路径、硬件编码器检测结果、窗口位置/尺寸（`window_geometry` / `window_size`）、分隔条比例（`convert_body_split` / `convert_left_split`）、折叠面板状态（`section_states`）、音频导出确认开关（`audio_export_confirm`）。
- `data/presets.json`：用户保存的转换预设。
- `temp/`：转换过程中的临时水印图、裁剪/试听临时文件等，任务结束自动清理。

以上目录均在 `.gitignore` 中。

## 常见问题

- **启动无反应/闪退**：源码运行用 `start_debug.bat` 查看控制台报错；exe 运行可检查同目录是否创建了 `data/` 与 FFmpeg 是否可用。
- **提示未找到 FFmpeg**：到「设置」页手动选择 `ffmpeg.exe` 或点击「重新检测」；exe 用户可把 FFmpeg 放入 exe 同目录 `tools\ffmpeg\bin\`。
- **视频裁剪「播放预览」无法播放**：需要 `ffplay.exe`（与 ffmpeg.exe 同目录或位于 `PATH`）；缺少时仍可使用内置逐帧预览与时间轴预览画面。
- **音频裁剪「试听」不可用**：试听基于 Windows 内置音频播放（仅 Windows 支持）；生成试听需要 FFmpeg。
- **字幕烧录选项不可用**：当前 FFmpeg 未包含 libass，请改用「嵌入为软字幕」或更换 full build。
- **硬件加速选项置灰或失效**：未检测到 GPU 编码器时将使用软件编码；运行失败会自动回退。
- **想恢复默认界面布局/设置**：「设置 → 数据、预设与布局」可恢复默认界面布局或全部默认设置。
- **想清理临时缓存**：设置页「清理临时缓存」会清空 `temp/`。
- **分享源码**：运行 `pack_for_share.bat` 生成 `MediaConverter-Source.zip`；或使用 `build_exe.bat` 构建 exe。

## 已知限制

- 「视频合并」「音频合并」功能已按需求移除，由「视频裁剪」「音频裁剪」取代。
- 视频裁剪为保证精确到帧会重新编码画面与音频；裁剪输出格式默认采用该格式的默认编码与画质参数。
- 音频裁剪的试听会先把当前裁剪 + 静音效果渲染成临时 WAV 再播放（长音频生成需要数秒）；选区静音在输出时通过时间轴音量滤镜实现。
- 「音频导出与换轨」：改为 MP4（ALAC）换轨时不额外保存独立 FLAC；独立无损音频可使用「直接导出音频」。
- 自动波形同步分析使用纯 Python FFT（1 kHz 单声道 + 2 秒窗口，搜索约 ±10 秒），无需 NumPy；新音频与原视频音轨差异过大或视频剪过/变速时会提示手动填写偏移。
- 图片转换质量固定作用于 JPG / WEBP / PDF；ICO / ICNS 为固定多尺寸图标输出。
- 转换页目标选 GIF 时使用默认 480 宽 / 12fps；需要更多参数请使用「其他功能 → 视频转 GIF」。
- `MediaConverter.exe` 未内置 FFmpeg（约 230 MB/个，体积过大），需系统安装 FFmpeg 或放在 exe 同目录 `tools\ffmpeg\bin\`。
