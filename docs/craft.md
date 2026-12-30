# 制作工艺与工具

配套脚本可直接调用、改写、组合或替换为其他工具链。方法原理与上下游衔接参阅 [制作工艺](../methods/craft.md)、[动态制作](../methods/production.md)、[选字与试排](../methods/fonts.md) 与 [官方宣传片制作案例](making-of.md)。

## 用代码生成动态图形并出片

先跑通不依赖外部图片、三维模型或在线接口的最短示例。请在仓库根目录执行命令，环境准备 `Node.js` 22+、`Python` 3.9+，以及带 `libx264` 编码器的 `ffmpeg` 与 `ffprobe`。各工具依赖按需安装，独立演示使用 `--no-save`，若同时用到两个 `Node.js` 包须在同一条命令中一并安装，接入自有工程时按项目规范管理依赖。

```sh
npm install --prefix craft --no-save --no-package-lock @napi-rs/canvas@1.2.1
node craft/motion.cjs --out out/mg
python3 craft/encode.py out/mg --fps 24 --frames 72 --out out/preview.mp4
```

[motion.cjs](../craft/motion.cjs) 逐帧生成从 `000000.png` 起算的连续序列，[encode.py](../craft/encode.py) 将其封装为成片。默认的 `960x540`、`72` 帧与 `24` 帧每秒仅作演示，正式输出通过 `--width`、`--height`、`--frames`、`--fps` 指定，画面宽高须为偶数。

脚本内置 `ease` 缓动、`spring` 阻尼回弹与 `wipe` 斜切遮罩函数，修改 `draw` 函数即可调整图形构成与运动节奏。传入 `--frame 36` 可在新目录单独复现指定帧，未改动帧直接复用既有序列，输出多版文件时请指定新目录与新文件名。

## 渲染三维产品模型与前后景合成

三维棚拍基于 `Blender` 5.2 的 `Cycles` 渲染器实测。[studio.py](../craft/studio.py) 内置无外部资产的几何体棚拍场景，直接运行将渲染 72 帧序列，加 `--transparent` 输出透明底，加 `--save` 留存 `studio.blend` 工程文件。

透明序列交给 `motion.cjs` 的 `--foreground` 组合三维主体，环形粒子轨道远侧画在三维主体后面、近侧画在前面完成遮挡合成，全程共用同一帧号。附加 `--wipe out/mg` 等参数可开启斜切转场，`--wipe` 后接另一套已合成好的同尺寸同帧号 `PNG` 序列，其中 `--frame 36` 仅演示过渡单帧，去掉即可输出整段。调整布光与机位可修改 `studio.py` 的 `lighting` 函数和摄影机轨迹，或打开 `.blend` 文件手调。

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python craft/studio.py -- --transparent --save --out out/studio
node craft/motion.cjs --foreground out/studio --out out/composite
python3 craft/encode.py out/composite --fps 24 --frames 72 --out out/studio.mp4
node craft/motion.cjs --foreground out/studio --wipe out/mg --frame 36 --out out/transition
```

接入自有资产时，用 `--model` 导入 `GLB` 或 `glTF` 模型，配合 `--hdri` 加载环境贴图。`--screen` 可将静态图或视频贴入 `--mesh` 指定的带 UV 独立屏幕网格（如 `Screen`），视频素材须提前对齐帧率与截取区间，画面上下颠倒时加 `--flip-v` 翻转，调试同样支持 `--frame` 单帧预览。

脚本内部已将 `Blender` 从 `1` 起算的时间轴对齐为零起始文件序列。渲染默认使用 `CPU`，具备兼容硬件时可传入 `--device METAL`、`OPTIX` 或 `CUDA` 启用显卡加速。`--save` 不会自动打包外部贴图，移动工程前请整理纹理路径。

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python craft/studio.py -- --model local/device.glb --hdri local/studio.exr --screen out/preview.mp4 --mesh Screen --flip-v --frame 36 --out out/device
```

示例屏幕材质以单层 `Principled BSDF` 叠加清漆层近似模拟屏幕玻璃，未建双层几何。导入金属度、粗糙度与法线贴图须设为非颜色数据（`Non-Color`），启用玻璃色散与折射会推高采样耗时，应先打样测算。`HDRI` 与 `PBR` 材质可从 [Poly Haven](https://polyhaven.com/) 等渠道获取并核对授权。脚本默认以 `AgX` 色彩管理直出 `PNG`，涉及强光反射与后期大幅调光时建议改用线性空间导出 `OpenEXR` 高位深素材。

## 将静态界面拆成对齐的透明图层

推近展示界面局部或制作分层视差时，准备自有可信的静态 `HTML` 文件交由无头浏览器拆层。所有可见元素（含背景底板）均标记并列的 `data-layer` 属性且不可互相嵌套，页面根节点保持透明。示例请先创建 `local/` 目录，将下方代码保存为 `local/layout.html`。

```html
<!doctype html>
<style>
  body { margin: 0 }
  .base { position: absolute; inset: 0; background: #092038 }
  button { position: absolute; top: 40%; left: 40%; font: 32px sans-serif;
           padding: 12px 28px; border: 0; background: teal; color: white }
</style>
<div class="base" data-layer="background"></div>
<button data-layer="action">OK</button>
```

[layers.cjs](../craft/layers.cjs) 调用 `Playwright` 与 `Chromium` 离线加载本地文件并禁用页面 `JavaScript`。`--scale` 在保持视口尺寸不变的前提下按倍率放大输出像素，先生成完整对照图 `reference.png`，再逐一隐藏其余层导出与画布等大的透明图层。

输出文件按文档流编号，`DOM` 顺序不等同于 `z-index` 叠放层级，合成前应先叠回各层与 `reference.png` 比对。还原真实产品界面时，依据授权录屏或脱敏源码重建静态结构，不加载外部脚本。

```sh
npm install --prefix craft --no-save --no-package-lock @napi-rs/canvas@1.2.1 playwright@1.62.1
npm exec --prefix craft -- playwright install chromium --only-shell
node craft/layers.cjs --file local/layout.html --width 960 --height 540 --scale 2 --out out/layers
```

其他现成工具可按场景选用。终端交互可用 `VHS` 按脚本时间表回放脱敏输入并录制序列，多图层动态排版可借助 `Remotion` 逐帧控制遮罩与位移，大尺寸矢量与位图可用 `Sharp` 批量栅格化。

## 合成动作音效、提取节拍与字标转曲

音频生成、节拍分析与字体转曲建议在独立的 `Python` 虚拟环境（实测为 `3.12`）中安装 `numpy`、`librosa` 与 `fonttools`。

`macOS` / `Linux`

```sh
python3 -m venv .venv
. .venv/bin/activate
```

`Windows PowerShell`

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

[foley.py](../craft/foley.py) 读取 [`craft/events.json`](../craft/events.json) 格式的时间点清单，其中 `t` 单位为秒，`type` 可选 `key`、`enter`、`click`、`whoosh`，`gain` 为 `0` 到 `1` 的可选相对增益，据此合成按键、点击与风声等 `48 kHz` 立体声动作音效轨。`motion.cjs` 的 `--audio` 参数调用 `ffmpeg` 读取实际 `PCM` 波形计算逐帧 `RMS` 振幅，用来驱动局部图形半径变化，长段音乐请使用合规授权音轨。需要估计鼓点与强起音位置时，另用 [beats.py](../craft/beats.py) 输出节拍帧号与半秒能量曲线。

```sh
python -m pip install numpy librosa
python craft/foley.py craft/events.json --duration 3 --out out/effects.wav
python craft/beats.py out/effects.wav --fps 24 --out out/beats.json
node craft/motion.cjs --audio out/effects.wav --out out/pulse
python craft/encode.py out/pulse --fps 24 --frames 72 --audio out/effects.wav --out out/pulse.mp4
```

制作单行图形字标时，[outline.py](../craft/outline.py) 可读取自有合规 `OTF` 或 `TTF` 字体文件，将文字转为独立 `SVG` 路径，支持 `--spacing` 按字体设计单位微调字距。仓库不含字体文件，该脚本不处理连字与复杂塑形排版。

```sh
python -m pip install fonttools
python craft/outline.py local/title.otf "标题" --spacing 30 --out out/title.svg
```

通过 `--srt` 可向编码脚本传入 `SRT` 文件添加可开关软字幕，`--crf` 独立控制压缩画质，下方示例将两者一并演示，单独封装字幕时可去掉 `--audio`。需要定制样式的烧录硬字幕，则在画面渲染或图层合成阶段直接绘入图像序列，并留存时码文件备查。

`local/captions.srt` · `UTF-8`

```srt
1
00:00:00,250 --> 00:00:02,750
硅基4A
```

```sh
python craft/encode.py out/pulse --fps 24 --frames 72 --audio out/effects.wav --srt local/captions.srt --crf 21 --out out/captions.mp4
```

## 编码成片与技术复检

[encode.py](../craft/encode.py) 接收已合成完毕的同尺寸偶数宽高 `PNG` 序列，编码器不做透明度检查，分层素材须在编码前完成底板合成。脚本校验帧序列连续性与整数帧率，混音音轨与画面总时长误差不超过一帧，软字幕时长不越界。编码输出为 `H.264` 8 位 `yuv420p`，写入 `BT.709` 矩阵转换与色彩标记（不做跨色域色彩管理变换），画质由 `--crf` 控制（默认 `17`，数值越小码率越高）。

出片后运行 `tools/audit_video.py` 执行技术质检，配合全片连播核对帧数与音画时长对齐情况，排查细线与字缘闪烁、暗部色带以及半透明叠层黑边。

```sh
python tools/audit_video.py out/pulse.mp4 --out-dir out/check --size 960x540 --fps 24 --duration 3 --require-audio
```

## 致谢

感谢以下工具与参考资产来源的开发者及维护者。

* **工具** [Blender](https://www.blender.org/)、[FFmpeg](https://ffmpeg.org/)、[@napi-rs/canvas](https://github.com/Brooooooklyn/canvas)、[Playwright](https://playwright.dev/)、[NumPy](https://numpy.org/)、[librosa](https://librosa.org/)、[FontTools](https://github.com/fonttools/fonttools)、[VHS](https://github.com/charmbracelet/vhs)、[Remotion](https://www.remotion.dev/)、[Sharp](https://sharp.pixelplumbing.com/)
* **参考资产来源** [Poly Haven](https://polyhaven.com/)
