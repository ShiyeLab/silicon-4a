# 独立发单与协作

## 建单

主代理先读[项目入口](../AGENTS.md)，在工作根目录执行。默认反重力主理，只有 `Codex` 就选第二种。每单只建一次。

```sh
python3 tools/prepare.py new 春季活动
python3 tools/prepare.py new 夏季活动 --mode codex
```

本单存放在 `projects/片名/`。接手已有项目时读取本单 `team.txt`，缺省为混合分工。分工只影响本单的默认委托。可在同一对话兼岗或按需分开协作。若工具与项目分放两个目录，在项目根调用工具的实际路径，`new` 和 `pack` 同时加 `--workspace .`。制作工具按工作目录找项目。

## 创作

主代理把现行委托放进 `request.md`。只附创作所需的原件。策划开始前按[策划方法](../methods/planning.md)理解任务。交给文案时明确选中哪份提案、哪些内容要保留，按[文案方法](../methods/copywriting.md)完成整稿。要独立对照时用同一套委托和原件。

外部对话只收文字时，可将方法与选定的原件合成一份委托。下面两次分别交策划与文案。

```sh
python3 tools/prepare.py pack 春季活动 --source 介绍.md
python3 tools/prepare.py pack 春季活动 --source 介绍.md --plan 001.md
```

`--source` 可重复，按顺序收录 `source/` 下的文本。没有文字原件可以省去。图像、音视频等用 `--attachments` 声明并另附。`--plan` 选取 `plans/` 里的指定原稿。工具只在本地生成 `dispatch.md`，重发另存。可直接制作或按[制作接续](production.md)发单。

## 把制作交给执行者

需要跨对话出图、试制或处理声音时，可在交付目录里写短委托 `执行.md`。说明想验证什么、可用的原件和渠道、实际交付位置与规格，工艺交给执行者判断。若有付费授权，写明允许的服务与范围，凭证留在运行环境。制作样段或全片时，工具生成的 `委托.md` 已有原件链接，具体制作要求可在发单前合入本单，或写进同目录的 `执行.md` 并指向该委托。

在 `Codex` 打开本轮目录，读该委托即可。只有 `Codex` 时可以在当前对话直接完成，无需另开执行者。另一台设备接手时，连同所需原件一起交付，保留相对路径。不要交出完整私人工作区。

已经安装并登录终端 `Codex` 时，可用[终端入口](../tools/worker.py)。以下命令默认只预览。

```sh
python3 tools/worker.py "projects/春季活动/production/002-art/执行.md"
```

本单允许启动终端执行者后，追加 `--run`。它以委托所在目录为工作目录，将任务通过标准输入交给一次 `codex exec`，保留工作区沙箱。若已将 `codex` 配置为 `zsh` 函数，可加 `--zsh` 调用该函数。没有终端或不允许启动时，直接交给已打开的 `Codex`。回稿时核对真实产物、源件和执行结果，创作取舍由原导演或美术完成。

## 生图渠道

按委托使用 `Codex` 的生图工具，或让它执行已获准的自有接口。附带的[单图工具](../tools/generate_image_openai.py)只处理文字生成单图。参考图编辑选支持编辑的工具，保留原图。

```sh
python3 tools/generate_image_openai.py --check
```

检查离线运行。自有接口只读当前环境的 `OPENAI_API_KEY`。接口和预算获准后，执行者可用 `python3 tools/generate_image_openai.py --prompt-file 构思.txt --out 定调.png` 发起一次请求。模型依次取 `--model`、`OPENAI_IMAGE_MODEL` 或脚本默认值。按账号支持的模型使用。失败后保留原因，不自动换渠道或重试。

## 保留经验

沿用本单已有的委托、稿件和评语。值得推广的方法要能解释不同题材上的判断。可以研究出色的作品和工艺，具体镜头和画风留给这一次创作。
