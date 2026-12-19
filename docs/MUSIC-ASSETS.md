# 音乐 / 音频素材合规：识别、许可与数据源

> 本文解决的是：项目里有一段音乐/音频/BGM/MIDI/音色库，**它到底能不能随项目发**。
> 工具能做的是「读声明 + 查指纹 + 按分发形态判级」；它不能替代法务，也不能证明权利链完整。

## 1. 为什么音乐比代码依赖更难

代码依赖的许可通常在 `package.json` / `dist-info` / `LICENSE` 里，工具能逐包读。音乐不一样：

- 一段音频常常没有嵌入许可，或者只写了 `© 2024 某某`——**版权声明不是许可**。
- 音乐通常同时涉及 **词曲（composition）**、**录音（master）** 和 **同步（sync）** 三层权利；
  一个 CC 许可可能只覆盖授权人拥有的那一层。
- 广告/短视频里的「占位音频」经常经过二次编码、转码、裁切，原始来源极难追。
- 音色库（SoundFont / 采样包）的授权还取决于**采样来源**与**分发条款**；有的整体看似公共领域，个别音色却禁商用。
- 识别服务（Shazam / AcoustID / AudioTag）只能回答「像哪首歌」，**不回答「你有没有授权」**。

所以本工具的设计原则和代码审计一致：**只认写明的许可；认不出就是 `UNKNOWN`，绝不默认当免费。**

## 2. 用法

```bash
# 离线：读嵌入标签 + sidecar
python3 bin/license-audit.py <项目> --audio --mode distribute

# 可选：AcoustID 指纹识别（只传指纹和时长，不传音频）
export ACOUSTID_CLIENT_KEY="..."   # 在 acoustid.org 注册应用后获得
export ACOUSTID_USER_KEY="..."     # 2027-01-01 起查询需要；从现在起就建议配置
python3 bin/license-audit.py <项目> --audio --identify --mode distribute
```

`--identify` 需要 `fpcalc`（Chromaprint 命令行工具）在 `PATH` 中，或通过 `--fpcalc` / `$FPCALC` 指定。

## 3. 证据从哪里来（优先级从高到低）

1. **同名 sidecar**：`<name>.license.json` / `.license.txt` / `.license` / `.LICENSE` / `.LICENSE.txt`
2. **文件内显式许可字段**：ID3 `TXXX: LICENSE`、Vorbis `LICENSE=`、MP4 `©cpy`/`cprt`（若内容像许可）、WAV `ICOP`、SF2 `ICOP` 等
3. **许可 URL**：`license_url` / `WCOP` / Creative Commons 链接
4. **版权声明里出现的许可线索**：例如 `All rights reserved`、`CC BY 4.0`
5. 以上都没有 ⇒ `UNKNOWN`

> `TCOP` / `©cpy` / `ICOP` 里只有 `© 2024 某某` 时，工具只把它记为版权声明，不会当成许可。
> MIDI 的版权 meta 事件、SF2 的 `ICOP` 也一样：**文本只是线索，不是授权**。

sidecar JSON 推荐字段：

```json
{
  "title": "Example BGM",
  "artist": "Example Artist",
  "license": "CC-BY-4.0",
  "license_url": "https://creativecommons.org/licenses/by/4.0/",
  "source": "https://example.com/music/123",
  "attribution": "Example Artist — Example BGM (CC BY 4.0)",
  "isrc": "XX-XXX-00-00000"
}
```

## 4. 判定口径

复用 `policy.json` 的 `license_classes` 动作矩阵；`audio` 段只补音频别名、条目与平台条款。

| 许可 | internal | service | distribute | 说明 |
|---|---|---|---|---|
| `CC0-1.0` / `Public-Domain` | ✅ | ✅ | ✅ | 仍需核实「公有领域」声明的出处 |
| `CC-BY-*` | ✅ | ✅ | ✅ | 必须能给出作者 + 来源 + 许可链接；缺则 ⚠️ `ATTENTION` |
| `CC-BY-SA-*` | ✅ | ⚠️ | ⛔ | 衍生作品须同协议共享 |
| `CC-BY-ND-*` | ✅ | ✅ | ⚠️ | 不得修改/演绎 |
| `CC-BY-NC-*` | ⚠️ | ⛔ | ⛔ | 禁商用；广告/赞助/付费产品都算商用 |
| `All-Rights-Reserved` | ⚠️ | ⛔ | ⛔ | 未取得授权不得使用 |
| `Royalty-Free` / 平台条款 | ✅ | ✅ | ⚠️ | 免版税 ≠ 免版权，须读具体条款 |
| 未声明 / 认不出 | ❓ | ❓ | ❓ | `--strict` 时退出码 2 |

平台条款（Pixabay、YouTube Audio Library、Epidemic Sound、Artlist、Uppbeat、Soundstripe、AudioJungle/Envato、Storyblocks 等）
在 `policy.json` 的 `audio.custom_patterns` 里登记为 `custom`，分发时给 `ATTENTION`，提醒保存条款快照。

## 5. 识别服务与资料站：能不能用、怎么用

> 以下是 2026-12 的公开信息核对；服务和条款会变，以官方页面为准。

### 5.1 已集成 / 可直接用

| 工具 | 能做什么 | 许可 / 条款 | 我们的用法 |
|---|---|---|---|
| **AcoustID** | 用 Chromaprint 指纹查曲目，返回 MusicBrainz 录音 ID、标题、艺人 | 对**非商业用途免费**；商业应用需通过 [acoustid.biz](https://acoustid.biz/) 登记；约 3 次/秒；2027-01-01 起查询需要**用户 API key**（否则错误码 21） | `--identify` 可选调用；用户自带 key；只传指纹+时长；不内置 key |
| **Chromaprint / `fpcalc`** | 生成音频指纹 | 自身 MIT，含 FFmpeg LGPL-2.1 部分，整体按 **LGPL-2.1** 处理 | 外部命令，不随包分发；子进程调用 `fpcalc -json` |
| **MusicBrainz** | 曲目元数据 | 核心数据 **CC0**；补充数据 **CC BY-NC-SA 3.0** | 本版本只使用 AcoustID 返回的录音 ID/标题/艺人；不批量下载数据 |
| **FFmpeg** | 解码、转码、看编码器版本 | 默认 **LGPL-2.1+**；`--enable-gpl` 构建为 **GPL-2+** | 工具不调用；报告里可用于解释编码器/年代线索 |
| **TiMidity++** | MIDI 渲染 | **GPL-2+**（Debian copyright 复核） | 外部工具，不随包分发 |

### 5.2 可以用于研究，但不适合自动集成

| 工具/站点 | 原因 |
|---|---|
| **AudioTag.info** | 上传的是**完整音频**；其 Terms of Use 会要求你授予 AudioTag 分发/展示上传内容的许可，曲目还会进入其数据库。工具不做自动上传，建议只在明确知情时手动使用。 |
| **MidiShow** | MIDI 分享站，用户上传；许可信息不完整，不是版权登记/授权数据库。适合找线索，不适合当「已授权」证据。 |
| **Internet Archive** | 逐项许可不同；EAWPats 这类音色库自身是作者自定义条款，不是标准开源许可。使用前读条目里的说明。 |
| **Wayback Machine** | 网页存档，内容版权仍归原作者；只能作为溯源证据，不能证明许可。 |
| **GitHub / HuggingFace 数据集** | 仓库级 license 不代表每个文件都可商用；见下表。 |
| **Discmaster / Archive ISOs** | 老软件/镜像检索；内容许可逐项不同。 |
| **Bilibili API / 网页公开信息** | 可用于核对发布时间等公开元数据；遵守平台条款，不把别人的视频/音频当素材。 |
| **失传媒体中文维基等社区资料** | 适合找线索与假说；不是权利登记，不能替代授权文件。 |

### 5.3 不建议自动集成

| 工具 | 原因 |
|---|---|
| **Shazam** | 没有面向公众的官方识别 API；非官方客户端存在 ToS/稳定性风险。 |
| **Pangle（穿山甲）广告物料 CDN** | 广告物料不是公开素材库；内部源站/物料库不对外。可以看公开响应头做研究，但不要批量抓取/再分发其素材。 |
| **商业识别 API（AudD / ACRCloud 等）** | 需要付费/合同，且各有条款；如果未来要接，应做成显式的可选适配器，不要把 key 写进仓库。 |

### 5.4 常见数据集/音源许可（截至 2026-12）

| 数据集/音源 | 许可 | 备注 |
|---|---|---|
| `pozalabs/ComMU-code` | MIT（代码） | 数据集本身的发布条款要另看；不要只凭代码 license 推断数据可商用 |
| `lucasnfe/adl-piano-midi` | **仓库未声明 license** | 基于 Lakh MIDI 并混入抓取文件；商用/再分发风险高，按 `UNKNOWN` 处理 |
| `shiehn/chord-melody-dataset` | MIT | 仍要核对其中每首曲子的来源 |
| `asigalov61/Pub-Piano-MIDI-Dataset` | **CC-BY-NC-SA-4.0** | 禁商用；名称里的 Public 不是公有领域 |
| `amaai-lab/MidiCaps` | **CC-BY-SA-4.0** | 可商用但衍生须同协议 |
| `EAWPats`（Eric A. Welsh） | **fameware（自定义）** | 多数 patch 作者称为 public domain；模拟鼓组与 pistol 相关文件**禁商用**；非私用需署名；不得为盈利出售整套。使用前读原文并剔除受限音色 |
| 视频里的“426SF2”/400 多套 SF2 | 逐个不同 | 主要来自 Internet Archive；不能整体当成一个许可 |

## 6. 一个真实案例：广告占位曲的溯源（2026-11）

B 站视频 [《全国网民洗脑几亿遍的“诡异广告小曲”…》](https://www.bilibili.com/video/BV1HZ1szzEAa)（BV1HZ1szzEAa）
演示了公开技术手段能走到哪一步：

- 从穿山甲渲染器/公开 CDN 响应头找到 48 kHz 原始文件，`Last-Modified: 2022-08-08`；
- 从 MP3 的 `Lavf55.10.100` + FFmpeg 提交历史，把制作时间推到 **2013-06 的 28 小时窗口**；
- 用频谱/谐波比对 400+ 套 SF2，找到 **EAWPats 的 acpiano patch**；
- 用 Reconstructed MIDI 全网扫了约 16 万首（GitHub MIDI 仓库、ComMU、ADL Piano、Pub-Piano、MidiCaps、shiehn MusicXML、Discmaster、Archive ISOs），并用 AcoustID / AudioTag / MidiShow 查——**命中为零**；
- 结论：它很可能是 2013 年某位新手/学生随手生成的 16 秒 8 小节练习小样，9 年后被当成占位音频；原作者无法通过公开手段确认。

这个案例给工具的三条教训：

1. **「找不到原作者」不等于「可以随便用」**——反而意味着来源不明，按保留所有权利处理。
2. **识别/溯源是两件事**：AcoustID 没命中，只能说明曲库没收录，不能推出无版权。
3. **音色库自身也有许可**：EAWPats 是 fameware，部分音色禁商用；如果只查「曲子像不像」，会漏掉这一层。

## 7. 工具不能自动判断的部分

- 权利归属与授权链（谁拥有词曲、谁拥有录音、是否独家、是否已授权给平台）。
- 同步许可：把音乐配进视频/广告/游戏通常需要词曲 + 录音 + 同步三方面的许可。
- 平台 Content ID 认领、白名单、地区限制。
- 采样/混音/翻唱是否构成改编，以及 ND/SA 是否被触发。
- 音色库中每个采样/预置的来源与再分发条款。
- 合同/EULA 里的自定义条款。

**结论：工具输出是风险筛查和证据整理，不是法律意见。**

## 8. 参考链接

- AcoustID Web Service：<https://acoustid.org/webservice>
- AcoustID 2027 用户 key 公告：<https://blog.acoustid.org/posts/2026-11-19-user-api-keys-required-for-lookups/>
- Chromaprint：<https://github.com/acoustid/chromaprint>
- MusicBrainz 数据许可：<https://musicbrainz.org/doc/About/Data_License>
- AudioTag Terms of Use：<https://user.audiotag.info/register>
- FFmpeg 许可：<https://github.com/FFmpeg/FFmpeg/blob/master/LICENSE.md>
- TiMidity++（Debian copyright 复核，GPL-2+）：<https://tracker.debian.org/media/packages/t/timidity/copyright-2.14.0-8>
- EAWPats 许可原文（Debian legal 邮件存档）：<https://www.mail-archive.com/debian-legal@lists.debian.org/msg13088.html>
- ComMU-code：<https://github.com/pozalabs/ComMU-code>
- adl-piano-midi：<https://github.com/lucasnfe/adl-piano-midi>
- shiehn/chord-melody-dataset：<https://github.com/shiehn/chord-melody-dataset>
- Pub-Piano-MIDI-Dataset：<https://huggingface.co/datasets/asigalov61/Pub-Piano-MIDI-Dataset>
- MidiCaps：<https://huggingface.co/datasets/amaai-lab/MidiCaps>
- 视频案例（第三方内容，仅作研究引用）：<https://www.bilibili.com/video/BV1HZ1szzEAa>
