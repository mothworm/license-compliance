# 第三方组件与归属声明

**本工具没有第三方运行时依赖，也不随包分发任何第三方代码/二进制/字体/图片。**
运行时只用 Python 3 标准库；可选的外部命令与服务只在用户显式开启 `--identify` 时调用，**不随包分发**。

| 类别 | 情况 |
|---|---|
| 运行时依赖 | 无（`import` 全部来自标准库） |
| 随包二进制 | 无 |
| 可选外部命令 | `fpcalc`（Chromaprint，LGPL-2.1；仅 `--identify` 时调用，需用户自行安装） |
| 可选外部服务 | AcoustID（查询指纹；非商业免费，商业需另行登记；不随包分发） |
| 打包的字体 / 图片 / 图标 | 无 |
| 从其他项目复制的代码片段 | 无 |
| 协议全文的来源 | MIT / ISC / BSD / Unlicense 使用仓库内联的官方文本；GPL / LGPL / Apache-2.0 / MPL-2.0 / CC0 的全文**不随包分发**，运行时从系统 `/usr/share/common-licenses/` 读取，取不到就拒绝生成 |

## 可选外部工具 / 服务（不随包分发）

| 名称 | 用途 | 许可 / 条款 | 是否随包分发 | 备注 |
|---|---|---|---|---|
| Chromaprint / `fpcalc` | 生成音频指纹 | Chromaprint 自身 MIT，含 FFmpeg LGPL-2.1 部分，整体按 **LGPL-2.1** 处理 | 否 | 用户自行安装；我们只以子进程调用 `fpcalc -json` |
| AcoustID | 用指纹查询曲目 | 服务对**非商业用途免费**；商业应用需通过 acoustid.biz 登记；2027-01-01 起查询需用户 API key | 否 | 只上传指纹 + 时长；不内置任何 API key |
| MusicBrainz | 曲目元数据（AcoustID 结果链接） | 核心数据 **CC0**；补充数据 **CC BY-NC-SA 3.0** | 否 | 本版本只使用 AcoustID 返回的录音 ID/标题/艺人，不批量下载数据 |
| FFmpeg | 报告中用于说明音频编码/年代线索 | 默认 LGPL-2.1+；启用 `--enable-gpl` 时为 GPL-2+ | 否 | 本工具不调用 FFmpeg；如需调用请遵守其许可 |
| TiMidity++ | MIDI 渲染（如果用户自行使用） | GPL-2+ | 否 | 仅作为外部工具；不随包分发 |
| Internet Archive / 各类 MIDI 数据集 | 溯源与检索 | **逐项许可不同**（CC0/CC-BY/CC-BY-SA/CC-BY-NC-SA/无声明都有） | 否 | 使用前逐个核对；`adl-piano-midi` 仓库当前无 license，`Pub-Piano-MIDI-Dataset` 是 CC-BY-NC-SA-4.0 |

## 为什么"没有依赖"也要写这份文件

"没有第三方组件"是一个**结论**，不是默认状态。不写下来，读者无法区分两种情况：

- 真的没有（本文档的情况）
- 有，但没人整理

工具的自审也这么认为：它只在**确实存在**第三方组件或随包二进制时要求归属声明，所以这份文件是**给人看的**，不是给检查器看的。

## 引入第三方时怎么更新

任何第三方代码 / 二进制 / 字体 / 素材进入本仓库时：

1. 在表格里登记：名称、版本、协议、来源 URL、用途
2. 跑 `python3 bin/license-audit.py . --mode distribute`
3. 若协议是 copyleft 或需保留 NOTICE，按工具提示补齐

批量生成草稿：`python3 bin/license-audit.py . --emit-third-party THIRD-PARTY.md`（**草稿**，发布前仍需人工复核）。
