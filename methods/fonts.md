## 选字与试排

先用客户指定且有权使用的字体，沿用本片已选的美术方案。真实界面、封面和标识保留原貌。新排文字还没定字体时，从下表试起。美术指导可以另选合适的授权字体，也可以自己设计字形。

| 用途 | 试排起点 | 字体与许可 |
| --- | --- | --- |
| 中文对白、旁白字幕 | 思源黑体 SC Medium | [Medium](https://raw.githubusercontent.com/adobe-fonts/source-han-sans/release/OTF/SimplifiedChinese/SourceHanSansSC-Medium.otf) · [许可](https://github.com/adobe-fonts/source-han-sans/blob/release/LICENSE.txt) |
| 中文信息文字 | 思源黑体 SC Regular 或 Medium | [Regular](https://raw.githubusercontent.com/adobe-fonts/source-han-sans/release/OTF/SimplifiedChinese/SourceHanSansSC-Regular.otf) · [其他字重](https://github.com/adobe-fonts/source-han-sans/tree/release/OTF/SimplifiedChinese) · [许可](https://github.com/adobe-fonts/source-han-sans/blob/release/LICENSE.txt) |
| 中文标题、品牌文案 | 用实际标题比较思源黑体和思源宋体的不同字重 | [思源宋体各字重](https://github.com/adobe-fonts/source-han-serif/tree/release/OTF/SimplifiedChinese) · [许可](https://github.com/adobe-fonts/source-han-serif/blob/release/LICENSE.txt) |
| 英文、数字 | Inter，中英混排时调匀字面大小和基线 | [下载](https://github.com/rsms/inter/releases/latest) · [许可](https://github.com/rsms/inter/blob/master/LICENSE.txt) |
| 有书写感的短句 | 可试霞鹜文楷 | [下载](https://github.com/lxgw/LxgwWenKai/releases/latest) · [许可](https://github.com/lxgw/LxgwWenKai/blob/main/OFL.txt) |
| 有动势的短标题 | 可试得意黑 | [下载](https://github.com/atelier-anchor/smiley-sans/releases/latest) · [许可](https://github.com/atelier-anchor/smiley-sans/blob/main/LICENSE) |

把重要标题排进真实镜头。对白字幕先试无底条的排法，在明暗变化最大、画内文字最密的地方按目标尺寸和原速试看。能否一遍读完，读完还能看清主体吗？据此调字号、断行、位置和对比度。胶囊底条和角色配色留给有明确设计需要的场合。

先查本机和本单原件，缺字重时按需从官方取得，遇到合集选用其中的文件。可把字体放在本单的 `source/fonts/`，直接从文件加载，无需全局安装。交接时留下实际使用的字体名、字重、版本和来源。上表五套字体采用 [SIL OFL 1.1](https://openfontlicense.org/ofl-faq/)，随工程转交字体文件时一并保留该版本的版权声明和许可。

导出时查渲染器实际加载的字体文件或字体名，用片中出现的汉字、标点、英文和数字检查缺字和意外替换。指定字体不可用时，补齐文件或明确选用替代字体，再看导出结果。
