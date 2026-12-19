# license-compliance —— 开源协议与音乐素材合规审计（工作区自建，零依赖）

回答这几个问题，且**不需要装任何东西**：

1. 这个项目自己声明的是什么协议？
2. 它依赖/打包了哪些东西，各自是什么协议？
3. 按我们的策略和「分发形态」，哪些是**违规**、哪些只要**补义务**就能发？
4. （可选 `--audio`）项目里的音乐/音频/BGM/MIDI/音色库，有没有明示许可？能不能随项目发？

> 依赖：**仅 Python 3 标准库**（连 PyYAML 都不用）。**默认不联网**、不写仓库外；
> 只有 `--audio --identify` 会调用外部 `fpcalc`（Chromaprint）和 AcoustID，且只发送音频指纹。
> 形态：**独立 CLI + 一份配套 skill**（`SKILL.md`）。不装任何东西也能直接跑。

## 安装与运行（给外部使用者）

**不用安装。** 只有一个 Python 脚本，零第三方依赖：

```bash
git clone <本仓库地址> license-compliance
cd license-compliance
python3 bin/license-audit.py <要审的项目> --mode distribute
```

要求 Python 3.8+（只在 3.11 上验证过）。Windows / macOS / Linux 都能跑，不需要 `pip install`。

**退出码**（直接拿去做 CI 判据）：

| 码 | 含义 |
|---|---|
| 0 | 通过（内部形态下即使有 copyleft 依赖也算通过——它约束的是"对外分发"） |
| 1 | 有 `VIOLATION`：按当前分发形态不能发 |
| 2 | 有 `UNKNOWN` 且加了 `--strict`：**认不出的协议不许默认当作通过** |
| 3 | 用法错误 / 文件读不到 / 策略文件缺失 |

**当 DSH skill 用**（可选）：把 `SKILL.md` 放到 DSH 的 skills 目录即可，模型会自动在"要发布/要不要能商用/协议冲突"这类话题上启用它：

```bash
mkdir -p ~/.dsh/skills/license-compliance
cp SKILL.md ~/.dsh/skills/license-compliance/
```

**接进 GitHub Actions**（可选，放在"生成构建产物之后、发布之前"）：

```yaml
- uses: actions/setup-python@v5
  with: { python-version: '3.12' }
- run: python3 bin/license-audit.py . --mode distribute --strict
```

> 它和 `actions/dependency-review-action` **互补不替代**：那边只看包管理器能解析到的依赖，
> 看不到你 vendored 进去的二进制、也看不到"项目自己根本没有 LICENSE"这种要命的事。

## 快速开始

```bash
cd <本仓库目录>

# 1）审计一个项目（默认按「对外分发」这个最严形态判定）
python3 bin/license-audit.py <你的项目>

# 2）只看某种形态
python3 bin/license-audit.py <项目> --mode internal     # 纯内部使用
python3 bin/license-audit.py <项目> --mode service      # 做 SaaS
python3 bin/license-audit.py <项目> --mode distribute   # 对外分发（默认）

# 3）顺带扫描 Python 环境里的已装包
python3 bin/license-audit.py <项目> --python-env <你的 venv 或 site-packages 路径>

# 4）缺归属清单时，直接生成一份草稿
python3 bin/license-audit.py <项目> --emit-third-party <项目>/THIRD-PARTY.md

# 4b）要发布时，把 LICENSE 文件正经生出来（只搬权威全文，不自己拼）
python3 bin/license-audit.py <项目> --emit-license MIT --holder "你的名字"
python3 bin/license-audit.py <项目> --emit-license Apache-2.0   # 长文本照搬系统官方全文

# 5）音乐/音频素材：读标签 + sidecar（默认离线）
python3 bin/license-audit.py <项目> --audio --mode distribute

# 5b）可选：再用 AcoustID 做指纹识别（需要 fpcalc + 环境变量 ACOUSTID_CLIENT_KEY）
python3 bin/license-audit.py <项目> --audio --identify --mode distribute

# 6）改完策略或改完脚本，跑回归自测（全量断言，每个都对应一个真踩过的坑；数量以最后一行输出为准）
python3 bin/selftest.py
```

报告落在 `out/<项目名>-<时间>.md`。终端摘要之外，退出码可用作 CI 门禁：
`0` 通过 / `1` 有违规 / `2` 有无法判定且加了 `--strict`。

## 音乐 / 音频素材（`--audio`）

适用：项目里有 `mp3 / wav / flac / ogg / opus / m4a / aac / aiff / wma / mid / midi / sf2`，想知道「这些音乐能不能随项目发」。

```bash
python3 bin/license-audit.py <项目> --audio --mode distribute
```

它做的事：

- 读**文件内标签**：ID3v1/v2（MP3）、Vorbis comment（FLAC/Ogg）、MP4 atom（M4A）、RIFF INFO（WAV）、AIFF 文本块、MIDI 的版权/标题 meta 事件、SF2 的 `ICOP/INAM/ISFT`。
- 读**同名 sidecar**（优先级高于嵌入标签）：`<name>.license.json` / `<name>.license.txt` / `<name>.license`，以及 `.LICENSE` / `.LICENSE.txt`。
- 把许可归一到 `policy.json` 里的 id，用同一套「分发形态」判定；**没写许可就是 `UNKNOWN`**，不会默认当免费。
- 对 `CC-BY*` 类，如果缺作者/来源/许可链接，会把 `OK` 降为 `ATTENTION`：署名不完整就不算合规。

sidecar JSON 示例（放在 `assets/bgm.mp3` 旁，命名 `assets/bgm.license.json`）：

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

音频许可判定口径（与代码依赖共用动作矩阵）：

| 证据 | 分发形态下的判定 |
|---|---|
| `CC0-1.0` / `Public-Domain` | ✅ `OK`（仍建议核实「公有领域」声明的出处） |
| `CC-BY-*` | ✅ `OK`，但必须有完整署名；缺则 ⚠️ `ATTENTION` |
| `CC-BY-SA-*` | ⛔ `VIOLATION`（衍生作品须同协议共享） |
| `CC-BY-ND-*` | ⚠️ `ATTENTION`（不得修改/演绎） |
| `CC-BY-NC-*` | ⛔ `VIOLATION`（禁商用；广告/赞助/付费产品都算商用） |
| 保留所有权利 / `All-Rights-Reserved` | ⛔ `VIOLATION` |
| 免版税 / 平台条款（Pixabay、YouTube Audio Library、Epidemic Sound 等） | ⚠️ `ATTENTION`：免版税 ≠ 免版权，须读具体条款 |
| 没写许可 / 认不出 | ❓ `UNKNOWN`；加 `--strict` 时退出码 `2` |
| MIDI / SoundFont 的内嵌版权文本 | 只是线索，不等于许可；没有明示许可仍是 `UNKNOWN` |

### 可选：指纹识别（`--identify`）

```bash
export ACOUSTID_CLIENT_KEY="..."   # 到 acoustid.org 注册应用；不要写进仓库/命令历史
# 2027-01-01 起 AcoustID 查询还需要用户 API key：
export ACOUSTID_USER_KEY="..."
python3 bin/license-audit.py <项目> --audio --identify --mode distribute
```

- 需要 `fpcalc`（Chromaprint 的命令行工具）在 `PATH` 里，或用 `--fpcalc` / `$FPCALC` 指定。
- 只把**指纹 + 时长**发给 AcoustID，不上传音频；识别结果会写进报告，但**识别≠授权**。
- AcoustID 对**非商业用途免费**，商业应用需通过 [acoustid.biz](https://acoustid.biz/) 另行登记；请求上限约 3 次/秒。
- 我们从 2026-12 的官方公告起按「应用 key + 用户 key」设计：2027-01-01 后没有用户 key 的查询会被拒绝（错误码 21）。
- 不做 Shazam/AudioTag 的自动上传：前者没有官方公开 API，后者的 ToS 会让你上传的文件进入其数据库并授予它分发许可。

具体工具对比、数据源许可与不能自动判断的部分，见 [`docs/MUSIC-ASSETS.md`](docs/MUSIC-ASSETS.md)。

### 它不能做什么

- 不能判断「谁拥有版权」：AcoustID 只回答「像哪首歌」；版权归属要看授权链/合同/登记。
- 不能替代**同步许可**：把音乐配进视频通常同时涉及词曲（composition）、录音（master）与同步权，CC 只覆盖授权人拥有的那部分。
- 不能判断采样、混音、Content ID 认领、平台条款是否被满足；这些要人工/法务。
- 不能把「找不到作者」当成「可以随便用」：找不到来源的素材一律按保留所有权利处理。

## 判定口径

### 四个判定等级

| 等级 | 含义 | 该怎么办 |
|---|---|---|
| ⛔ `VIOLATION` | 当前分发形态下不可发布 | 换依赖，或改用别的分发形态 |
| ❓ `UNKNOWN` | 协议缺失、认不出、或上游写的是人话 | **必须人工确认**，不能当合规 |
| ⚠️ `ATTENTION` | 可以发布，但要做动作 | 附许可文本 / 提供源码 / 署名 |
| ✅ `OK` | 无附加义务 | —— |

**`UNKNOWN` 一律不降级为 `OK`**：认不出就等于没确认，这条是故意的。

### 分发形态决定结论（同一份依赖，结论可能完全不同）

| 协议类型 | 纯内部使用 | 做 SaaS | 对外分发 |
|---|---|---|---|
| 宽松（MIT/Apache-2.0/BSD/ISC） | ✅ | ✅ | ✅（须留声明与 NOTICE） |
| 弱 copyleft（MPL/EPL/LGPL） | ✅ | ✅ | ⚠️ 改过的文件要开源 / 允许替换库 |
| 强 copyleft（GPL） | ✅ | ⚠️ | ⛔ |
| 网络 copyleft（AGPL） | ✅ | ⛔ | ⛔ |
| 源码可见但非开源（SSPL/BUSL/Elastic/CC-NC） | ⚠️ | ⛔ | ⛔ |
| 无协议 / `UNLICENSED` | ❓ | ❓ | ❓ |

另有一条**同族规则**：项目自身就是 GPL-3.0 时，GPL-3.0 的依赖不算违规（见 `policy.json` 的
`same_family_allowed`）。这是最常见的反对意见，所以单独实现了；但 AGPL 依赖不会被这条放过。

### SPDX 表达式按语义判定，不是字符串比对

- `MIT OR Apache-2.0` → **任选一支合规即可**，所以按最好的那支判 → ✅
- `MIT AND GPL-3.0` → 必须同时满足 → 取最坏的那支 → ⛔
- `Apache-2.0 WITH LLVM-exception` → 已知例外条款可放行
- `GPL-3.0-or-later` / `-only` → 归一到基础版本

## 覆盖范围（已在真实项目上验证）

| 生态 | 方式 | 状态 |
|---|---|---|
| Node / npm / pnpm | 读 `package.json` + 扫 `node_modules`（含 pnpm 软链与 `.pnpm` 存储） | ✅ 完整 |
| Python | `pyproject.toml` + `*.dist-info/METADATA`（含 PEP 639 `License-Expression`） | ✅ 完整 |
| **随包第三方二进制** | 扫 `.exe/.dll/.so/.dylib/.jar/...` 并找同目录 `LICENSE*` | ✅ 完整（最容易被漏的一类） |
| 项目自身协议 | `LICENSE`/`COPYING` 文本特征识别（30+ 条特征，区间取最早声明） | ✅ |
| Rust | 只提示存在 `Cargo.lock`，不猜 | ⚠️ 请另跑 `cargo deny check licenses` |
| Go | 只提示存在 `go.mod` | ⚠️ 请另跑 `go-licenses check ./...` |
| Java/PHP/Ruby | 只提示清单文件存在 | ⚠️ 未覆盖 |
| 音乐/音频素材 | `--audio` 读嵌入标签与 sidecar；`--identify` 可选 AcoustID 指纹 | ✅ 标签/sidecar；⚠️ 授权仍需人工，识别≠授权 |

## 发布前检查清单

### 一、先定「我出什么协议」（出向）

| 你的目标 | 建议 | 理由 |
|---|---|---|
| 想让别人随便用、生态最大 | **MIT** | 最短、最无争议；缺点是没有专利条款 |
| 想开放但保留专利与商标保护 | **Apache-2.0** | 明确专利授权 + 终止条款；须保留 NOTICE |
| 国内项目、想要中文语境 | **MulanPSL-2.0** | 宽松型，与 Apache-2.0 同类 |
| 想让衍生作品也必须开源 | **GPL-3.0** | 传染整个衍生作品，商业集成分受限 |
| 想连 SaaS 都开源 | **AGPL-3.0** | 网络交互即触发，云厂商最忌讳 |
| 内部项目，暂不打算开源 | 不写 LICENSE + `"private": true` | 但**不要**在没有协议时对外发代码 |

⚠️ **没有 LICENSE 文件 ≠ 「随便用」，而是「默认全保留版权」**——既保护不了你，也没人敢用。
这条工具会直接判 `VIOLATION`。

**定下来之后，把文件生出来**（省得从网页复制、粘贴错版本）：

```bash
python3 bin/license-audit.py <项目> --emit-license MIT --holder "你的名字或组织"
```

出证的三条硬规矩：

| 规矩 | 为什么 |
|---|---|
| **只搬权威全文**：短文本内置（MIT/ISC/BSD/Unlicense），长文本直接照搬 `/usr/share/common-licenses/`（GPL/LGPL/Apache/MPL/CC0） | 自己拼一份协议全文，比没有协议文件危险得多——少一句话就可能改写法律效果 |
| **本机没有权威全文的协议，拒绝生成**（AGPL-3.0 / EPL-2.0 / CC BY 系列） | 它会打印官方地址让你自己下，**不会**编一份给你 |
| **已存在就不覆盖**，要改加 `--force` | 防止手滑把别人（或上游）的 LICENSE 冲掉 |

**发布到两个地方，各要一份元数据，别只放 LICENSE：**

| 目的地 | 必须有的 | 常见坑 |
|---|---|---|
| GitHub 仓库 | 根目录 `LICENSE` + README 里写一句协议名 | GitHub 靠**文件名**自动识别（`LICENSE`/`LICENSE.md`/`COPYING` 都行），改成 `LICENSE.txt` 之外的怪名就不显示 |
| npm / 插件市场 | `package.json` 的 `"license": "MIT"`（**SPDX 标识，不是 "MIT License"**）+ `files` 里含 `LICENSE` | 只写文件不写字段 ⇒ 包页面显示「未知协议」；`files` 漏了 LICENSE ⇒ 装包的人手里没有协议文本 |

装成插件还要多两件事：`"private": false`（否则 npm 拒发）、以及随包图标/字体的授权（走下面「一·五」的素材台账）。

### 一·五、素材也要登（工具只能扫一部分）

项目里用了他人的图片/字体/图标/音乐/引文，就复制 `templates/ASSET-LICENSES.md` 到项目根、逐行登记。
发布前 `grep -nE '\| *(⬜|⛔)' ASSET-LICENSES.md` 必须是空——**留一行 ⬜ 就等于没核过**。
CC 七种组合的判定口径（NC⇒`VIOLATION`、ND⇒`ATTENTION`、纯 BY⇒`OK`）已进策略库。

**音频/音乐/BGM/MIDI/SoundFont 先跑 `--audio`**（见上文），工具会把标签/sidecar 里的许可与判定填进报告初表；
但它不判断授权链，也不能代替素材台账里的人工核销。图片/字体/图标/视频/引文仍然要人工登记。

### 二、再查「我吃了什么协议」（入向）

1. `--mode distribute` 跑一遍，先清 ⛔；
2. ❓ 逐条人工确认（尤其 `UNLICENSED`、整句人话的许可字段）；
3. ⚠️ 逐条落实动作，写进 `THIRD-PARTY.md`；
4. 交付物里确认这些文件真的在：`LICENSE`、`THIRD-PARTY.md`、各 copyleft 组件的许可全文。

### 三、外包给 CI（可选）

GitHub 侧原生就有 PR 门禁，和本工具互补（它查依赖图，本工具查随包二进制）：

```yaml
- uses: actions/dependency-review-action@v4
  with:
    fail-on-severity: high
    allow-licenses: MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, 0BSD, MPL-2.0
```

本地 pre-push 钩子：

```bash
python3 projects/license-compliance/bin/license-audit.py . --mode distribute >/dev/null || {
  echo "协议合规检查未通过，先跑 license-audit 看报告"; exit 1; }
```

## 工作区内已发现的真实问题（截至 2026-11-07）

> **自审一条（2026-11-07）**：这个工具审自己也是 `⛔ VIOLATION`——它没有 `LICENSE`。
> 这是**故意的**：内部工具，不对外发布，写 `"private": true` 语义即可。
> 一旦要开源，照 `§发布前检查清单·一` 选一个（这类小工具用 MIT 最省事）。工具不替项目做例外——它只报告。

审计 `od/`（Apache-2.0 的 OpenDesign 打包树，1134 个组件）后：

| 问题 | 判定 | 说明 |
|---|---|---|
| `@ffmpeg-installer/linux-x64`、`@ffprobe-installer/linux-x64` 为 **GPLv3** | ⛔ 违规 | 安装包里随附 GPL 版 ffmpeg 二进制；要么改用 LGPL 构建（不含 x264 等 GPL 组件），要么接受整体 GPL 化，要么运行时下载而不是随包分发 |
| 缺 `THIRD-PARTY.md` | ⛔ 违规 → **已修** | 用 `--emit-third-party` 生成，仍属草稿，发布前需人工复核 |
| `@powerformer/vela-cli` 声明 `UNLICENSED` | ❓ | 上游明确「未授权」，随包分发它风险最高，建议找上游确认 |
| 随包 `7z.exe/7z.dll`（LGPL + unRAR 限制） | ⚠️ | 已在归属清单里登记；分发须附 `License.txt` |

> 注意：`od/THIRD-PARTY.md` 是**本地补的文件**，od 升级重建后会丢，需重新生成。

## 已知局限（别把它当法律意见）

- **`--emit-license` 只解决"文件在不在、文本对不对"，解决不了"选得对不对"**——协议选择是商业判断
  （要不要允许闭源集成、要不要专利授权、要不要网络条款），工具只给对照表。
  另外它**不会**生成 `NOTICE`（Apache-2.0 分发时需要，内容取决于你用了什么）、也不会改 `package.json`。

1. **协议识别是启发式**，不是 ScanCode 级别的权威判定。低频/魔改协议会落到 `UNKNOWN`——这是设计意图，不是 bug。
2. **只看文件头**：主许可名字一定在开头；聚合了第三方许可的大文件（scipy/pandas/opencv 那种）不会误判。代价是"许可名写在文件中间"的非标准文件可能认不出。
3. **跨协议兼容性只做了同族一条最粗规则**。GPL-2.0-only 与 GPL-3.0、Apache-2.0 与 GPL-2.0 这类真实冲突需要人工/法务判断。
4. **不判断"链接方式"**：LGPL 静态链接 vs 动态链接的义务不同，工具看不出你怎么链的。
5. **npm 元数据经常本身是错的**（上游写错 license 字段），工具只能照抄并标 `UNKNOWN`。
6. **素材许可只能扫一部分**：音频/音乐/BGM/MIDI/SoundFont 可用 `--audio` 读标签与 sidecar；
   图片 / 字体 / 图标 / 视频 / 引文 仍扫不到。所有素材都要走人工台账
   `templates/ASSET-LICENSES.md`（复制到项目根改 `ASSET-LICENSES.md`）。
   即便 `--audio` 判了 `OK`，也只是「文件里写明的许可在当前形态下允许分发」，不等于权利链完整。
7. **闭源是合同不是协议**：EULA / 商业许可没有统一清单，工具只能按"未授权"处理（`UNLICENSED`、`proprietary`、
   `all rights reserved`、`SEE LICENSE IN` ⇒ `UNKNOWN`/`custom`），具体条款必须人读。

## 授权与署名

**MIT License**，全文见 [`LICENSE`](LICENSE)。

```
Copyright (c) 2026 小蓝鲸今天在做什么呢 (@mothworm)
```

署名用**笔名 + GitHub 账号**的形式，把展示身份与代码身份显式对应起来：光写昵称，
别人无法确认这是同一个人的产物；光写账号，读者又不知道作者是谁。这样一行两个信息都有。

本仓库的协议文件由**本工具自己**生成（不是从网页手抄的），因此能被它自己的嗅探器重新识别：

```bash
python3 bin/license-audit.py . --emit-license MIT \
        --holder "小蓝鲸今天在做什么呢 (@mothworm)"
```

> 想改协议或换署名时注意：**已经发布的 LICENSE 不要回头改版权行**——别人已基于旧版本获得授权，
> 历史要可追溯。要调整就新增一份声明，而不是修改已有记录。

## 关于作者

工具和视频是同一个人做的：

- GitHub：[@mothworm](https://github.com/mothworm)
- B 站：[小蓝鲸今天在做什么呢](https://space.bilibili.com/3747577210079975)

## 维护

- **加协议**：改 `policy.json` 的 `licenses`（加一行）或 `custom_patterns`（认人话）；
- **改判定口径**：改 `license_class` 的 `actions`；改之前先跟用户确认，这等于改公司合规政策；
- **加识别特征**：改 `bin/license-audit.py` 的 `TEXT_SIGNATURES`，**改完必须跑 `bin/selftest.py`**。
- **加音频许可/平台条款**：改 `policy.json` 的 `audio.license_aliases` / `audio.licenses` / `audio.custom_patterns`；
- **改音频解析/识别**：改 `bin/license-audit.py` 的 `音乐 / 音频素材` 段，**改完必须跑 `bin/selftest.py`**。

开发时踩过的坑（都已固化成断言，别再踩）：

| 坑 | 现象 | 现在怎么防 |
|---|---|---|
| pnpm 的 `node_modules` 全是软链 | `os.walk` 扫到 28 个 node_modules、0 个包 | 改用 `scandir` + 直读路径 |
| 聚合许可文件 | scipy 判成 AGPL、pandas 判成 GPL | 只嗅文件头 + 跳过 `*-3RD-PARTY*` + 「最早的声明算数」 |
| 整句人话当表达式解析 | GSAP 的许可被切成叫 `Standard` 的假协议 | `is_spdx_expression()` 先做类型判断 |
| 括号剥离太粗暴 | `ISC License (ISCL)` → `ISC License (ISCL`，别名全失效 | 只剥整体包裹的括号 |
| 优先级顺序匹配 | 7-Zip 的 LGPL+unRAR 被判成纯 LGPL | 「更具体的规则优先」+ 按出现位置取最早 |
| `str.replace` 静默失配 | 改了代码但没生效，白测一轮 | 打补丁必须带 `assert 搜索串 in 源`，改完跑自测 |