---
name: license-compliance
description: 审计项目/仓库的开源协议与音乐/音频素材许可——识别自身协议、清点依赖与随包分发的第三方二进制、按 SPDX 表达式判定违规与分发义务，也支持 --audio 读音频/MIDI/音色库的标签与 sidecar，--identify 用 AcoustID 做指纹识别；也用于反向选型"我要发布该用什么协议"。触发词：开源协议、许可证、license、GPL、AGPL、LGPL、MPL、Apache-2.0、MIT、SPDX、协议兼容、协议冲突、合规检查、能不能商用、能不能闭源、开源合规、THIRD-PARTY、第三方归属、NOTICE、发布前检查协议、生成 LICENSE、出协议文件、开源我该用哪个协议、发布到 GitHub 用什么协议、插件协议、素材许可、图片许可、字体许可、素材台账、音乐版权、音乐许可、音频版权、音频许可、BGM、配乐、音效、音色库、SoundFont、MIDI、AcoustID、听歌识曲、音乐来源。
license: 内部自建，零第三方依赖
metadata:
  canonical: /data/dshworkspace/projects/license-compliance/
  script: /data/dshworkspace/projects/license-compliance/bin/license-audit.py
  selftest: /data/dshworkspace/projects/license-compliance/bin/selftest.py
---

# 开源协议合规（license-compliance）

一句话：**先定分发形态，再判协议。** 同一份依赖，"纯内部用"和"对外分发"的结论可以完全相反（GPL 依赖只在分发时才真出事）。

细节全在 `projects/license-compliance/README.md`；本文件只放跑法与判级口径。

## 第一步：定分发形态（它决定后面一切）

| 形态 | 什么时候用 |
|---|---|
| `internal` | 只在内部跑，不交付、不发布 |
| `service` | 做 SaaS / 网络服务，用户远程交互，不交付二进制 |
| `distribute` | 发布仓库、交付安装包/镜像/固件、卖二进制（**默认，最严**） |

用户没交代形态时按 `distribute` 跑并说明这一点——宁可多报，也别把风险放过去。

## 第二步：跑

```bash
cd /data/dshworkspace/projects/license-compliance

python3 bin/license-audit.py <项目目录> --mode distribute
python3 bin/license-audit.py <项目目录> --python-env /data/pylibs   # 连 Python 已装包一起查
python3 bin/license-audit.py <项目目录> --emit-third-party <项目>/THIRD-PARTY.md
# 出证：把 LICENSE 正经生出来（只搬权威全文；本机没有的会拒绝，不会自己拼）
python3 bin/license-audit.py <项目目录> --emit-license MIT --holder "名字"
python3 bin/license-audit.py <项目目录> --emit-license Apache-2.0

# 音乐/音频素材：读标签 + sidecar（默认离线）
python3 bin/license-audit.py <项目目录> --audio --mode distribute
# 可选：再用 AcoustID 做指纹识别（需要 fpcalc + ACOUSTID_CLIENT_KEY；2027-01-01 起还要 ACOUSTID_USER_KEY）
python3 bin/license-audit.py <项目目录> --audio --identify --mode distribute
```

零依赖；**默认不联网**。只有 `--identify` 会调用外部 `fpcalc` 和 AcoustID（只传指纹，不传音频）。
只读项目目录 + 写 `out/`。终端摘要够用；全表在 `out/<项目>-<时间>.md`。
退出码可做门禁：`0` 通过 / `1` 有违规 / `2` 有无法判定且加了 `--strict`。

## 第三步：按判级说话

| 等级 | 含义 | 怎么回用户 |
|---|---|---|
| ⛔ `VIOLATION` | 当前形态下不可发布 | 给出替换依赖 / 改形态 / 买商业授权三条出路 |
| ❓ `UNKNOWN` | 缺失、认不出、上游写的是人话 | **要求人工确认**，明确说"没确认完" |
| ⚠️ `ATTENTION` | 可发布，但要补动作 | 逐条列出要附什么、要提供什么源码 |
| ✅ `OK` | 无附加义务 | 一句话带过，别铺开 |

**`UNKNOWN` 永远不算合规。** 认不出就等于没确认——这是工具里刻意做的选择，回话时也别替它降级成"应该没事"。

报告里的 SPDX 表达式按语义判过，可以直接信：`MIT OR GPL-3.0` 选 MIT 放行、`MIT AND GPL-3.0` 取最坏、`WITH LLVM-exception` 例外放行、项目自身是 GPL 时同族 GPL 依赖不算违规。

## 工具覆盖不到、必须补嘴的地方

- **Rust / Go / Java / PHP / Ruby**：工具只提示清单文件存在。要逐包结论得另跑 `cargo deny check licenses`、`go-licenses check ./...`、`mvn license:add-third-party`，别拿提示当"没问题"。
- **链接方式**：LGPL 静态链接要开源、动态链接不用，工具看不出你怎么链的。
- **跨协议兼容**：`GPL-2.0-only` 与 `GPL-3.0`、`Apache-2.0` 与 `GPL-2.0` 这类真冲突只有同族规则兜底，其余要人工/法务。
- **素材许可（图片 / 字体 / 图标 / 音频 / 视频 / 引文）**：图片/字体/图标/视频/引文仍然扫不到；
  音频/音乐/BGM/MIDI/SoundFont 可以用 `--audio` 读**文件内标签与 sidecar**，但工具不判断授权：
  ① 识别（AcoustID）只回答「像哪首歌」，不代表有授权；② 音乐常同时涉及词曲、录音、同步许可；
  ③ 没有来源或许可的素材一律按「保留所有权利」处理。
  其余素材必须走人工台账：`/data/dshworkspace/projects/license-compliance/templates/ASSET-LICENSES.md`（复制到项目根改 `ASSET-LICENSES.md`）。
  三条最容易翻车的：① ND 连裁切/调色都算改编 ② NC 的"商业"包括广告、赞助、内部产品
  ③ SA 会传染到引用它的整篇文档。

结论统一加一句边界：这是合规风险筛查，**不是法律意见**。

## 用户问"我该用什么协议发布"（反向选型）

读 `README.md` 的「一、先定我出什么协议」选型表（MIT / Apache-2.0 / MulanPSL-2.0 / GPL-3.0 / AGPL-3.0 / 不发布各自的适用场景）。

配套两条硬事实，回答时要说：
- **没有 LICENSE ≠ 随便用**，而是"默认全保留版权"——既保护不了作者，也没人敢用。工具会直接判 `VIOLATION`。
- 选了 Apache-2.0 就要维护 `NOTICE`；选 GPL/AGPL 就等于接受商业化受限。

## 改策略或改脚本之后

```bash
python3 bin/selftest.py     # 全量断言，每个对应一个真踩过的坑
```

`policy.json` 一改就等于改公司合规口径——先跟用户确认再动。

## 这类任务的固定动作

1. 先问/定分发形态；
2. 跑审计，先清 ⛔，再逐个处理 ❓；
3. 缺归属清单就 `--emit-third-party` 生成草稿（记得说它是草稿，发布前要人工复核）；
4. 交付物里确认 `LICENSE`、`THIRD-PARTY.md`、copyleft 组件的许可全文**真的在**。
5. 项目里用了他人的图片/字体/音乐/引文，就多问一句"素材台账填了吗"——这部分工具替不了人。
   音频/音乐可以先跑 `--audio` 生成初表；有 `--identify` 需求时，先确认用户接受 AcoustID 的非商业条款/API key 要求，
   并且不要把 key 写进仓库或命令历史。识别失败或未命中时，不能当作"没有版权"。
6. 对方要"发布/上架"，就顺手把 LICENSE 生成掉并检查两处元数据：GitHub 认**文件名**（`LICENSE`）；
   npm/插件市场认 `package.json` 的 `"license"`（**SPDX 标识**）且 `files` 要含 LICENSE。只放文件不改元数据＝白放。
   注意 `--emit-license` 只保证"文件在、文本对"，**不解决"选得对不对"**，也不生成 `NOTICE`。