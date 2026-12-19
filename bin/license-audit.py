#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
license-audit.py —— 开源协议合规审计（零第三方依赖，只用标准库）

回答这些问题：
  1. 这个项目自己声明的是什么协议？（读 LICENSE 文本做特征识别）
  2. 它依赖/打包了哪些东西，各自是什么协议？（Node / Python / Rust / Go / 随包二进制）
  3. 按我们的 policy.json 和「分发形态」，哪些是违规、哪些要补义务？（支持 SPDX 表达式）
  4. （可选 --audio）项目里的音乐/音频/BGM/MIDI/音色库，有没有明示许可？
     可选 --identify 调 AcoustID 做指纹识别（只回答「像哪首歌」，不回答「有没有授权」）

用法：
  python3 bin/license-audit.py <项目目录> [选项]

选项：
  --mode MODE     internal | service | distribute（默认取 policy.json 的 default_mode）
  --policy PATH   策略文件，默认同目录上一级的 policy.json
  --python-env D  额外扫描一个 Python 环境目录（如 /data/pylibs）里的 *.dist-info
  --json          以 JSON 输出（给程序调用），不写 Markdown
  --verbose       终端里也打印依赖全表
  --max-depth N   目录遍历深度上限（默认 6）
  --out DIR       报告输出目录，默认 ../out
  --audio         扫音频/音乐素材（mp3/wav/flac/ogg/m4a/mid/midi/sf2 等），读标签与 sidecar 许可
  --identify      用 AcoustID + fpcalc 做指纹识别（隐含 --audio；需要 ACOUSTID_CLIENT_KEY，
                  2027-01-01 起还需要 ACOUSTID_USER_KEY；只上传指纹，不上传音频）
  --fpcalc PATH   fpcalc 可执行文件（默认取 $FPCALC 或 PATH 里的 fpcalc）

退出码：0 = 通过（可能有 ATTENTION）；1 = 有 VIOLATION；2 = 有 UNKNOWN 且 --strict；3 = 用法/环境错误

重要局限（别把它当法律意见）：
  - 协议识别是文本特征启发式，不是 ScanCode 级别的权威判定；低频/魔改协议会落到 UNKNOWN。
  - npm 元数据里的 license 字段经常不准（上游写错），识别到 SEE LICENSE 会去读文件兜底。
  - 兼容性只做了「同族 copyleft」这一条最粗的规则，跨协议的复杂兼容判断必须人工复核。
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from pathlib import Path

TOOL_VERSION = "0.2.0"

# ---------------------------------------------------------------------------
# 等级
# ---------------------------------------------------------------------------
OK, ATTENTION, UNKNOWN, VIOLATION = "OK", "ATTENTION", "UNKNOWN", "VIOLATION"
RANK = {OK: 0, ATTENTION: 1, UNKNOWN: 2, VIOLATION: 3}
RANK_NAME = {v: k for k, v in RANK.items()}

# ---------------------------------------------------------------------------
# 协议文本 / 别名的归一化表
# ---------------------------------------------------------------------------
ALIASES = {
    "apache 2": "Apache-2.0", "apache-2": "Apache-2.0", "apache 2.0": "Apache-2.0",
    "apache-2.0": "Apache-2.0", "apache license 2.0": "Apache-2.0",
    "apache 1.1": "Apache-1.1",
    "mit": "MIT", "mit license": "MIT", "the mit license": "MIT", "expat": "MIT",
    # 简写（PyPI 的 License 字段/Classifier 里很常见）：按惯例归到最常见的版本
    "apache": "Apache-2.0", "apache software license": "Apache-2.0",
    "apache 2.0 license": "Apache-2.0", "apache 2 license": "Apache-2.0",
    "apache license": "Apache-2.0", "apache license, version 2.0": "Apache-2.0",
    "bsd license": "BSD-3-Clause", "new bsd license": "BSD-3-Clause",
    "bsd 3-clause license": "BSD-3-Clause",
    "psfl": "PSF-2.0", "python software foundation license": "PSF-2.0",
    "isc license": "ISC", "isc license (iscl)": "ISC", "iscl": "ISC",
    "mit-cmu": "MIT-CMU", "cnri-python": "CNRI-Python",
    "bsd": "BSD-3-Clause", "bsd-3-clause": "BSD-3-Clause", "bsd 3-clause": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause", "bsd 2-clause": "BSD-2-Clause",
    "bsd-4-clause": "BSD-4-Clause",
    "0bsd": "0BSD",
    "zlib": "Zlib",
    "unlicense": "Unlicense", "the unlicense": "Unlicense",
    "wtfpl": "WTFPL",
    "cc0": "CC0-1.0", "cc0-1.0": "CC0-1.0",
    "cc-by-4.0": "CC-BY-4.0", "cc by 4.0": "CC-BY-4.0",
    "cc-by-sa-4.0": "CC-BY-SA-4.0",
    "mpl": "MPL-2.0", "mpl-2.0": "MPL-2.0", "mozilla public license 2.0": "MPL-2.0",
    "epl": "EPL-2.0", "epl-2.0": "EPL-2.0", "epl-1.0": "EPL-1.0",
    "cddl-1.0": "CDDL-1.0", "cddl-1.1": "CDDL-1.1",
    "lgpl": "LGPL-3.0", "lgpl-2.1": "LGPL-2.1", "lgpl-3.0": "LGPL-3.0",
    "lgpl-2.0": "LGPL-2.0",
    "gpl": "GPL-3.0", "gpl-2.0": "GPL-2.0", "gpl-3.0": "GPL-3.0",
    "gpl-2": "GPL-2.0", "gpl-3": "GPL-3.0",
    "gplv2": "GPL-2.0", "gplv3": "GPL-3.0", "gpl-2.0-only": "GPL-2.0",
    "gpl-2.0-or-later": "GPL-2.0", "gpl-3.0-only": "GPL-3.0", "gpl-3.0-or-later": "GPL-3.0",
    "agpl": "AGPL-3.0", "agpl-3.0": "AGPL-3.0",
    "sspl-1.0": "SSPL-1.0", "sspl": "SSPL-1.0",
    "busl-1.1": "BUSL-1.1", "elastic-2.0": "Elastic-2.0",
    "artistic-2.0": "Artistic-2.0", "artistic": "Artistic-2.0",
    "python-2.0": "Python-2.0", "psf-2.0": "PSF-2.0", "psf": "PSF-2.0",
    "mulanpsl-2.0": "MulanPSL-2.0", "mulan psl v2": "MulanPSL-2.0",
    "mulanpsl2": "MulanPSL-2.0",
    "ofl-1.1": "OFL-1.1",
    "unlicensed": "UNLICENSED", "none": "NOASSERTION", "noassertion": "NOASSERTION",
    "unknown": "NOASSERTION",
    "bsl-1.0": "BSL-1.0", "ms-pl": "MS-PL", "ncsa": "NCSA", "x11": "X11",
    "postgresql": "PostgreSQL", "json": "JSON", "ruby": "Ruby",
    "blueoak-1.0.0": "BlueOak-1.0.0",
    "unicode-dfs-2016": "Unicode-DFS-2016",
    "commons-clause": "Commons-Clause",
    "cc-by-nc-4.0": "CC-BY-NC-4.0",
    "cc-by-nd-4.0": "CC-BY-ND-4.0", "cc-by-nd": "CC-BY-ND-4.0", "cc by-nd": "CC-BY-ND-4.0",
    "cc-by-nc-sa-4.0": "CC-BY-NC-SA-4.0", "cc-by-nc-sa": "CC-BY-NC-SA-4.0",
    "cc-by-nc-nd-4.0": "CC-BY-NC-ND-4.0", "cc-by-nc-nd": "CC-BY-NC-ND-4.0",
    "cc-by-sa": "CC-BY-SA-4.0", "cc-by-nc": "CC-BY-NC-4.0", "cc-by": "CC-BY-4.0",
}

_WS = re.compile(r"\s+")


def norm(s):
    return _WS.sub(" ", (s or "").strip().lower())


def canon_id(raw):
    """把各种写法收敛成 policy 里的规范 id；认不出就原样（大写规范化）返回。"""
    if not raw:
        return "NOASSERTION"
    s = raw.strip()
    # 只剥"整体被括号包住"的情况；不能无条件砍掉尾部 ')'
    # 否则 "ISC License (ISCL)" 会变成 "ISC License (ISCL"，别名永远匹配不上（真实 bug）
    while s.startswith("(") and s.endswith(")"):
        s = s[1:-1].strip()
    s = s.replace("_", "-")
    key = norm(s)
    # CC 系列写法极散（"CC BY-NC-SA 4.0" / "cc-by-nc-sa-4.0" / "CC BY NC SA 4.0"）：
    # 先折叠空格/下划线/连字符成单连字符，再查别名表，免得为每种写法各写一条别名。
    if re.match(r"^cc[ \-]", key):
        key = re.sub(r"[\s_\-]+", "-", key).strip("-")
    if key in ALIASES:
        return ALIASES[key]
    # "-or-later" / "-only" / "+" 后缀：它们的 obligations 以基础版为准
    for suf in ("-or-later", "-only"):
        if key.endswith(suf):
            base_suf = norm(s[: -len(suf)]).rstrip("+").strip()
            if base_suf in ALIASES:
                return ALIASES[base_suf]
    # 去掉 + 后缀（或更新版）
    base = norm(s.rstrip("+").strip())
    if base in ALIASES:
        return ALIASES[base]
    # 已经长得像 SPDX id：MIT / Apache-2.0
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+-]{1,60}", s):
        return s
    return s


def expr_core(s):
    """去掉我们从 LICENSE 文件识别时追加的 '# 来自 xxx' 注释尾巴。"""
    return (s or "").split("  #")[0].strip()


KNOWN_SHORT_IDS = {
    "MIT", "ISC", "0BSD", "BSD", "ZLIB", "UNLICENSE", "WTFPL", "JSON", "RUBY", "X11",
    "NCSA", "PSF", "OFL", "UNLICENSED", "NOASSERTION", "APACHE", "GPL", "LGPL", "AGPL",
    "MPL", "EPL", "CDDL", "CC0", "BSL", "MS-PL", "MIT-0", "BSD-2-CLAUSE", "BSD-3-CLAUSE",
    "MIT-CMU", "CNRI-PYTHON", "ARTISTIC", "POSTGRESQL", "BUSL", "SSPL", "ELASTIC",
}


def _looks_like_license_id(t):
    if t in ("(", ")"):
        return True
    if t.upper() in ("AND", "OR", "WITH"):
        return True
    if norm(t) in ALIASES:
        return True
    if t.upper() in KNOWN_SHORT_IDS:
        return True
    # Apache-2.0 / BSD-3-Clause / MIT-0 / LGPL-2.1-with-unRAR 这类带版本段的 id
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9]*(?:[.-][A-Za-z0-9.]+)+", t))


def is_spdx_expression(s):
    """
    判断这串东西到底是不是 SPDX 表达式。
    必要性：npm 的 license 字段经常是整句人话（如 GSAP 的
    "Standard 'no charge' license: https://gsap.com/..."），
    如果直接丢进表达式解析器，会被切成一个叫 "Standard" 的假协议 id。
    """
    toks = tokenize(s or "")
    if not toks:
        return False
    if len(toks) == 1:
        return True
    if (s or "").strip().startswith("("):
        return True
    return all(_looks_like_license_id(t) for t in toks)


# ---------------------------------------------------------------------------
# LICENSE 文本特征识别
# ---------------------------------------------------------------------------
# 每条 = (spdx, 置信度, 必须同时出现的特征短语)。判定规则：
#   「谁先出现谁算数」—— 取特征短语里最早出现的那个位置，最小者胜。
# 为什么不是"按优先级取第一个匹配"：scipy / pandas / opencv 的 LICENSE 文件里
# 塞了一堆第三方许可文本，按优先级匹配会把它们判成 AGPL/GPL（真实误报）。
# 而主许可的名字一定出现在文件靠前的位置，所以位置最早 = 声明的就是这个。
TEXT_SIGNATURES = [
    # 7-Zip 这类：LGPL + unRAR 限制，必须单独认，否则会被误判成纯 LGPL
    ("LGPL-2.1-with-unRAR", "high", ("gnu lgpl", "unrar")),
    ("AGPL-3.0", "high", ("gnu affero general public license", "version 3")),
    ("LGPL-3.0", "high", ("gnu lesser general public license", "version 3")),
    ("LGPL-2.1", "high", ("gnu lesser general public license", "version 2.1")),
    ("LGPL-2.0", "medium", ("gnu library general public license", "version 2")),
    # 短写法："GNU LGPL" / "LGPL v2.1" —— 随包二进制的 License.txt 最常见
    ("LGPL-3.0", "high", ("gnu lgpl", "version 3")),
    ("LGPL-2.1", "high", ("gnu lgpl", "2.1")),
    ("LGPL-2.1", "medium", ("gnu lgpl",)),
    ("GPL-3.0", "high", ("gnu general public license", "version 3")),
    ("GPL-2.0", "high", ("gnu general public license", "version 2")),
    ("GPL-3.0", "medium", ("gnu gpl", "version 3")),
    ("GPL-2.0", "medium", ("gnu gpl", "version 2")),
    ("MPL-2.0", "high", ("mozilla public license", "2.0")),
    ("EPL-2.0", "high", ("eclipse public license", "2.0")),
    ("EPL-1.0", "high", ("eclipse public license", "1.0")),
    ("Apache-2.0", "high", ("apache license", "version 2.0")),
    ("MIT", "high", ("mit license",)),
    ("MIT", "high", ("permission is hereby granted, free of charge", "without restriction")),
    ("ISC", "medium", ("permission to use, copy, modify, and/or distribute", "isc")),
    ("BSD-3-Clause", "high", ("redistribution and use in source and binary forms", "neither the name")),
    ("BSD-2-Clause", "medium", ("redistribution and use in source and binary forms",)),
    ("SSPL-1.0", "high", ("server side public license",)),
    ("BUSL-1.1", "high", ("business source license",)),
    ("MulanPSL-2.0", "high", ("mulan", "permissive software license")),
    ("MulanPSL-2.0", "high", ("木兰宽松许可证",)),
    ("CC-BY-SA-4.0", "medium", ("creative commons", "attribution 4.0", "sharealike")),
    ("CC-BY-4.0", "medium", ("creative commons", "attribution 4.0")),
    ("CC-BY-NC-ND-4.0", "high", ("creative commons", "noncommercial", "noderivatives")),
    ("CC-BY-NC-SA-4.0", "high", ("creative commons", "noncommercial", "sharealike")),
    ("CC-BY-ND-4.0", "high", ("creative commons", "noderivatives")),
    ("CC-BY-NC-4.0", "medium", ("creative commons", "noncommercial")),
    ("CC0-1.0", "high", ("cc0 1.0 universal", "waiver")),
    ("Unlicense", "high", ("this is free and unencumbered software",)),
    ("WTFPL", "high", ("do what the fuck you want",)),
    ("BSL-1.0", "high", ("boost software license", "version 1.0")),
    ("OFL-1.1", "high", ("sil open font license", "1.1")),
    ("Artistic-2.0", "high", ("artistic license", "2.0")),
]


def sniff_text(text):
    """→ (spdx, confidence) or (None, None)。多处声明时取最早出现的那个。"""
    if not text:
        return None, None
    t = norm(text)
    matched = [(idx, spdx, conf, set(needles))
               for idx, (spdx, conf, needles) in enumerate(TEXT_SIGNATURES)
               if all(n in t for n in needles)]
    # 更具体的规则优先：若 A 的 needles 是 B 的真子集，A 只是 B 的泛化，丢掉 A。
    # （"GNU LGPL" 被 "GNU LGPL + unRAR" 吞掉，才不会被误判成纯 LGPL）
    survivors = [m for m in matched
                 if not any(m[3] < other[3] for other in matched)]
    best = None  # (位置, 表内序号, spdx, conf)
    for idx, spdx, conf, needles in survivors:
        # 取所有特征短语里最早出现的那个位置（不是 needles[0]）：
        # 7-Zip 的 "GNU LGPL" 在开头、"unRAR" 在后面，只按第一个 needle 定位
        # 会让它输给纯 LGPL 那条更早匹配的规则。
        pos = min(t.find(n) for n in needles)
        if pos < 0:
            pos = 10 ** 9
        cand = (pos, idx, spdx, conf)
        if best is None or cand[:2] < best[:2]:
            best = cand
    if best is None:
        return None, None
    return best[2], best[3]


LICENSE_FILE_RE = re.compile(r"^(licen[cs]e|copying|copyright|unlicense|notice)(\.(md|txt|rst|markdown))?$", re.I)
# 聚合文件：一堆第三方许可塞进同一个文件（scipy / pandas / opencv 都这样）
AGGREGATE_RE = re.compile(r"(3rd|third|depend|vendor|bundled|contrib|notice)", re.I)
SNIFF_HEAD = 4000  # 只嗅文件头：主许可的名字一定出现在开头


def read_text(p, limit=400_000):
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except Exception:
        return ""


def sniff_file(fp, head=SNIFF_HEAD):
    return sniff_text(read_text(fp, head))


def sniff_dir(dirpath):
    """在一个目录里找 LICENSE/COPYING 文件做识别。→ (spdx, conf, file)"""
    try:
        names = sorted(os.listdir(dirpath))
    except Exception:
        return None, None, None
    # 先看"主"许可文件：名字最标准者优先，聚合文件（*-3RD-PARTY*、*DEPENDENCIES*）直接跳过。
    # 在聚合文件里全文找关键词会命中"别人的"许可 —— 曾经把 scipy 判成 AGPL、pandas 判成 GPL。
    ordered = sorted(names, key=lambda n: (
        AGGREGATE_RE.search(n) is not None,
        0 if n.lower() in ("license", "licence", "copying", "license.txt", "license.md") else 1,
        len(n),
    ))
    for n in ordered:
        if not LICENSE_FILE_RE.match(n) or AGGREGATE_RE.search(n):
            continue
        fp = os.path.join(dirpath, n)
        if os.path.isfile(fp):
            spdx, conf = sniff_file(fp)
            if spdx:
                return spdx, conf, n
    return None, None, None


# ---------------------------------------------------------------------------
# SPDX 表达式：tokenize → 解析 → 展开成 DNF（每个分支 = 必须同时满足的一组 id）
# ---------------------------------------------------------------------------
TOKEN_RE = re.compile(r"\(|\)|[A-Za-z0-9][A-Za-z0-9.+-]*")


def tokenize(expr):
    return TOKEN_RE.findall(expr)


def to_dnf(expr):
    """返回 [[(id, exception_or_None), ...], ...]；解析失败就退化成单 id 列表。"""
    toks = tokenize(expr or "")
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take():
        t = peek()
        if t is not None:
            pos[0] += 1
        return t

    def parse_or():
        branches = parse_and()
        while peek() and peek().upper() == "OR":
            take()
            branches = branches + parse_and()
            if len(branches) > 64:  # 防止畸形表达式炸掉
                break
        return branches

    def parse_and():
        left = parse_factor()
        while peek() and peek().upper() == "AND":
            take()
            right = parse_factor()
            merged = []
            for a in left:
                for b in right:
                    merged.append(a + b)
                    if len(merged) > 64:
                        break
            left = merged or left
        return left

    def parse_factor():
        t = take()
        if t is None:
            return [[("NOASSERTION", None)]]
        if t == "(":
            inner = parse_or()
            if peek() == ")":
                take()
            return inner
        lic = canon_id(t)
        exc = None
        if peek() and peek().upper() == "WITH":
            take()
            exc = take()
        return [[(lic, exc)]]

    try:
        out = parse_or()
        # 合并重复分支
        seen, res = set(), []
        for b in out:
            k = tuple(sorted((i, e or "") for i, e in b))
            if k not in seen:
                seen.add(k)
                res.append(b)
        return res or [[("NOASSERTION", None)]]
    except Exception:
        return [[(canon_id(expr.split(" ")[0] if expr else "NOASSERTION"), None)]]


# ---------------------------------------------------------------------------
# 策略
# ---------------------------------------------------------------------------
class Policy:
    def __init__(self, path):
        self.path = path
        with open(path, "r", encoding="utf-8") as f:
            self.p = json.load(f)
        self.classes = self.p.get("license_classes", {})
        self.licenses = {k.upper(): v for k, v in self.p.get("licenses", {}).items()}
        self.exceptions = self.p.get("exceptions", {})
        self.same_family = self.p.get("same_family_allowed", {})
        self.rules = self.p.get("rules", {})
        self.custom_patterns = self.p.get("custom_patterns", [])
        # 音频/音乐素材的增量策略：复用全局 license_classes 的动作矩阵，
        # 只补音频特有的别名、许可条目与“平台条款”模式。代码审计不受影响。
        self.audio = self.p.get("audio", {}) or {}
        self.audio_aliases = {norm(k): v for k, v in (self.audio.get("license_aliases") or {}).items()}
        self.audio_licenses = {k.upper(): v for k, v in (self.audio.get("licenses") or {}).items()}
        self.audio_patterns = self.audio.get("custom_patterns") or []

    def info(self, spdx, audio=False):
        """→ (class, note)"""
        if not spdx:
            return "unknown", ""
        meta = self.licenses.get(spdx.upper())
        if audio:
            # 音频优先看自己的条目（Public-Domain / Royalty-Free / All-Rights-Reserved）
            meta = self.audio_licenses.get(spdx.upper()) or meta
        if not meta:
            meta = self.licenses.get(canon_id(spdx).upper())
        if not meta and audio:
            meta = self.audio_licenses.get(canon_id(spdx).upper())
        if not meta:
            # 厂商自定义许可：npm 元数据里常常是一整句话，不是 SPDX id
            low = spdx.lower()
            patterns = self.custom_patterns + (self.audio_patterns if audio else [])
            for pat in patterns:
                if pat.get("contains", "").lower() in low:
                    return pat.get("class", "custom"), pat.get("note", "")
            return "unknown", "策略里没有登记该协议"
        return meta.get("class", "unknown"), meta.get("note", "")

    def action(self, cls, mode):
        c = self.classes.get(cls, {})
        return c.get("actions", {}).get(mode, UNKNOWN)


# ---------------------------------------------------------------------------
# 依赖收集
# ---------------------------------------------------------------------------
class Dep:
    __slots__ = ("name", "version", "expr", "source", "kind", "path", "note")

    def __init__(self, name, version, expr, source, kind, path="", note=""):
        self.name = name
        self.version = version
        self.expr = expr
        self.source = source
        self.kind = kind
        self.path = path
        self.note = note

    def key(self):
        return (self.kind, self.name, self.version or "")

    def to_json(self):
        return {
            "name": self.name, "version": self.version, "license": self.expr,
            "source": self.source, "kind": self.kind, "path": self.path,
            "note": self.note,
        }


def _load_json(p):
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def collect_node(root, cfg, log):
    """扫 package.json + node_modules 里每个包的 package.json。"""
    deps = []
    pkg_root = os.path.join(root, "package.json")
    nm_dirs = []
    # 找所有 node_modules（限深度）
    for dirpath, dirnames, _ in os.walk(root):
        depth = dirpath[len(root):].count(os.sep)
        if depth > cfg["max_depth"]:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", ".venv", "venv")]
        if os.path.basename(dirpath) == "node_modules":
            nm_dirs.append(dirpath)
            dirnames[:] = []  # 不再往里递归找嵌套 node_modules 的父级
            continue
    # 项目自身
    meta = _load_json(pkg_root) if os.path.isfile(pkg_root) else None
    if meta:
        expr = _node_license(meta, root)
        deps.append(Dep(meta.get("name") or "(root)", meta.get("version", ""),
                        expr, "package.json", "project", pkg_root,
                        "项目自身声明"))
    count = 0
    for nm in nm_dirs:
        count += _scan_node_modules(nm, deps, root)
        # pnpm：真正的包都在 node_modules/.pnpm/<name@ver>/node_modules/<name>
        pnpm = os.path.join(nm, ".pnpm")
        if os.path.isdir(pnpm):
            try:
                for e in os.scandir(pnpm):
                    inner = os.path.join(e.path, "node_modules")
                    if e.is_dir() and os.path.isdir(inner):
                        count += _scan_node_modules(inner, deps, root)
            except Exception:
                pass
    log(f"  node: package.json {'有' if meta else '无'}, node_modules {len(nm_dirs)} 处, 扫到 {count} 个包")
    return deps


def _scan_node_modules(nm, deps, root):
    """
    直接 scandir 而不是 os.walk：npm 是实体目录、pnpm 全是符号链接，
    而 os.walk(followlinks=False) 默认不会下钻符号链接 —— 曾经因此 28 个
    node_modules 一个包都没扫到。scandir + 按路径读文件天然穿透软链。
    """
    n = 0
    try:
        entries = list(os.scandir(nm))
    except Exception:
        return 0
    targets = []
    for e in entries:
        if e.name.startswith("."):      # .bin / .pnpm / .cache / .modules.yaml
            continue
        if e.name.startswith("@"):      # @scope/
            try:
                for e2 in os.scandir(e.path):
                    targets.append((e2.path, f"{e.name}/{e2.name}"))
            except Exception:
                continue
        else:
            targets.append((e.path, e.name))
    for path, label in targets:
        pj = os.path.join(path, "package.json")
        m = _load_json(pj)
        if not m:
            continue
        # monorepo 的内部包是软链到 apps/*、packages/* 的，它们的 package.json
        # 常常不写 license（也无需写）—— 当成"协议不明"会造成大量假警报。
        real = os.path.realpath(path)
        kind = "npm"
        expr = None
        if real.startswith(os.path.abspath(root) + os.sep) and \
                (os.sep + "node_modules" + os.sep) not in real:
            kind = "workspace"
            expr = "内部包"
        if expr is None:
            expr = _node_license(m, path)
        deps.append(Dep(m.get("name") or label, m.get("version", ""),
                        expr, "node_modules", kind, pj))
        n += 1
    return n


def _node_license(meta, dirpath):
    lic = meta.get("license")
    if isinstance(lic, dict):
        lic = lic.get("type") or lic.get("name")
    if not lic and isinstance(meta.get("licenses"), list):
        parts = []
        for x in meta["licenses"]:
            if isinstance(x, dict):
                parts.append(x.get("type") or "")
            elif isinstance(x, str):
                parts.append(x)
        lic = " OR ".join([p for p in parts if p]) or None
    if isinstance(lic, str) and lic.upper().startswith("SEE LICENSE IN"):
        fname = lic.split("IN", 1)[1].strip() if "IN" in lic.upper() else ""
        target = os.path.join(dirpath, fname) if fname else dirpath
        if os.path.isfile(target):
            spdx, conf = sniff_file(target)
            if spdx:
                return f"{spdx}  # 来自 {fname}"
        spdx, conf, f = sniff_dir(dirpath)
        return (spdx + (f"  # 来自 {f}" if f else "")) if spdx else "NOASSERTION"
    if not lic:
        spdx, conf, f = sniff_dir(dirpath)
        if spdx:
            return f"{spdx}  # 无 license 字段，从 {f} 识别"
        return "NOASSERTION"
    return str(lic)


PY_CLASSIFIER = re.compile(r"License :: OSI Approved :: (.+)")


def collect_python(root, cfg, log):
    deps = []
    # 1) 项目自身 pyproject.toml
    pyproject = os.path.join(root, "pyproject.toml")
    if os.path.isfile(pyproject):
        try:
            import tomllib
            with open(pyproject, "rb") as f:
                data = tomllib.load(f)
            proj = data.get("project", {}) or {}
            lic = proj.get("license")
            expr = None
            if isinstance(lic, str):
                expr = lic
            elif isinstance(lic, dict):
                expr = lic.get("text") or (f"SEE LICENSE IN {lic['file']}" if lic.get("file") else None)
            if not expr:
                expr = ((data.get("tool", {}) or {}).get("poetry", {}) or {}).get("license")
            if expr:
                deps.append(Dep(proj.get("name", "(root)"), proj.get("version", ""),
                                str(expr), "pyproject.toml", "project", pyproject))
        except Exception as e:
            log(f"  pyproject.toml 解析失败: {e}")

    # 2) 声明依赖（只有名字，没有协议，标成待查）
    req = os.path.join(root, "requirements.txt")
    if os.path.isfile(req):
        n = 0
        for line in read_text(req).splitlines():
            line = line.split("#")[0].strip()
            if not line or line.startswith("-"):
                continue
            n += 1
        if n:
            log(f"  requirements.txt: {n} 条声明（协议需装上后用 --python-env 查）")

    # 3) Python 环境（*.dist-info）
    for env in cfg.get("python_envs", []):
        if not env or not os.path.isdir(env):
            continue
        found = 0
        try:
            entries = sorted(os.listdir(env))
        except Exception:
            continue
        for name in entries:
            if not name.endswith(".dist-info"):
                continue
            md = os.path.join(env, name, "METADATA")
            if not os.path.isfile(md):
                continue
            text = read_text(md, 200_000)
            mname = re.search(r"^Name:\s*(.+)$", text, re.M)
            mver = re.search(r"^Version:\s*(.+)$", text, re.M)
            # PEP 639 的 License-Expression 最可信（SPDX 表达式）；其次是老 License 字段，
            # 但它经常是整句人话（"New BSD License (see the [LICENSE](...) file)"），
            # 那就别硬解读 —— 转去读 License-File 指向的真实许可文本。
            mle = re.search(r"^License-Expression:\s*(.+)$", text, re.M)
            mlf = re.search(r"^License-File:\s*(.+)$", text, re.M)
            mlic = re.search(r"^License:\s*(.+)$", text, re.M)
            short_lic = None
            if mlic:
                v = mlic.group(1).strip()
                if v and v.upper() not in ("UNKNOWN", "NONE"):
                    short_lic = v
            expr = None
            if mle and mle.group(1).strip():
                expr = mle.group(1).strip()
            elif short_lic and len(short_lic) <= 40 and is_spdx_expression(short_lic):
                expr = short_lic
            if not expr:
                spdx, conf, f = None, None, None
                if mlf:
                    lfname = mlf.group(1).strip()
                    cand = os.path.join(env, name, lfname)
                    # License-File 可能指向 *-3RD-PARTY* 这种聚合文件，读了会误判
                    if os.path.isfile(cand) and not AGGREGATE_RE.search(os.path.basename(lfname)):
                        spdx, conf = sniff_file(cand)
                        f = lfname
                if not spdx:
                    spdx, conf, f = sniff_dir(os.path.join(env, name))
                if spdx:
                    expr = f"{spdx}  # 从 {f} 识别"
            if not expr:
                for m in PY_CLASSIFIER.finditer(text):
                    expr = m.group(1).strip()
                    break
            if not expr:
                # 兜底：把原始那句人话整串留着，让 policy 的 custom_patterns 去认
                expr = short_lic or "NOASSERTION"
            deps.append(Dep((mname.group(1).strip() if mname else name[:-10]),
                            (mver.group(1).strip() if mver else ""),
                            expr[:160], os.path.basename(env), "python",
                            os.path.join(env, name)))
            found += 1
        log(f"  python env {env}: {found} 个已装包")
    return deps


def collect_manifests(root, cfg, log):
    """Rust / Go：只做存在性提示，不假装能判定（诚实优先）。"""
    notes = []
    for f, label in (("Cargo.lock", "Rust"), ("go.mod", "Go"), ("composer.json", "PHP"),
                     ("Gemfile.lock", "Ruby"), ("pom.xml", "Java/Maven")):
        if os.path.isfile(os.path.join(root, f)):
            notes.append(label)
    if notes:
        log(f"  检测到 {', '.join(notes)}：这些生态需要专门的工具逐包判定（见 README「已覆盖/未覆盖」）")
    return notes


def find_vendored_binaries(root, cfg, log):
    """随包分发的第三方二进制：这类东西最容易漏掉归属义务。"""
    exts = set(e.lower() for e in cfg["rules"].get("vendored_binary_exts", []))
    min_size = cfg["rules"].get("vendored_binary_min_size", 102400)
    skip = set(cfg["rules"].get("skip_dir_names", []))
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        depth = dirpath[len(root):].count(os.sep)
        if depth > cfg["max_depth"]:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in skip]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in exts:
                continue
            fp = os.path.join(dirpath, fn)
            try:
                size = os.path.getsize(fp)
            except Exception:
                continue
            if size < min_size:
                continue
            spdx, conf, src = sniff_dir(dirpath)
            out.append(Dep(fn, "", (spdx or "NOASSERTION"),
                           f"随包二进制（{size // 1024}KB）", "vendored", fp,
                           f"归属文件: {src}" if src else "同目录未找到 LICENSE，需人工确认归属"))
    log(f"  vendored 二进制: {len(out)} 个（>={min_size // 1024}KB）")
    return out


def find_attribution(root, cfg):
    names = [n.lower() for n in cfg["rules"].get("attribution_files", [])]
    for dirpath, dirnames, filenames in os.walk(root):
        depth = dirpath[len(root):].count(os.sep)
        if depth > 2:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in set(cfg["rules"].get("skip_dir_names", []))]
        for fn in filenames:
            if fn.lower() in names:
                return os.path.join(dirpath, fn)
    return None


# ---------------------------------------------------------------------------
# 判定
# ---------------------------------------------------------------------------
def evaluate(dep, policy, mode, project_spdx, cfg, audio=False):
    """
    → dict(branches=[...], verdict, chosen, note, cls)
    对 OR：任一分支可接受即通过（这正是 SPDX 表达式的本意）。
    """
    core = expr_core(dep.expr)
    if is_spdx_expression(core):
        branches = to_dnf(core)
    else:
        # 整句人话，不是表达式：整串交给策略的 custom_patterns 去认，
        # 千万别切碎（否则会凭空造出一个叫 "Standard" 的协议）
        branches = [[(core, None)]]
    results = []
    for branch in branches:
        worst = OK
        details = []
        for lic, exc in branch:
            lic = canon_id(lic)
            cls, note = policy.info(lic, audio=audio)
            if exc and exc in policy.exceptions:
                act = policy.exceptions[exc].get("action", OK)
                eff_cls = "permissive"
                note = (note + "；" if note else "") + policy.exceptions[exc].get("note", f"例外条款 {exc}")
            else:
                act = policy.action(cls, mode)
                eff_cls = cls
                if exc:
                    note = (note + "；" if note else "") + f"未知例外 {exc}，按原协议从严"
            # 同族 copyleft：项目自身是 GPL/AGPL 时，同族依赖合法
            fam = policy.same_family.get(project_spdx or "", [])
            if act == VIOLATION and lic in fam:
                act = OK
                note = (note + "；" if note else "") + f"与项目自身协议 {project_spdx} 同族，合法"
            if RANK[act] > RANK[worst]:
                worst = act
            details.append({"license": lic, "class": eff_cls, "action": act, "note": note})
        results.append({"ids": details, "verdict": worst})

    # OR 择优：取等级最低的分支
    best = min(results, key=lambda r: RANK[r["verdict"]])
    return {
        "branches": results,
        "verdict": best["verdict"],
        "chosen": best,
        "note": "；".join(sorted({d["note"] for d in best["ids"] if d["note"]})),
    }


# ---------------------------------------------------------------------------
# 音乐 / 音频素材（--audio）
# ---------------------------------------------------------------------------
# 设计原则：零第三方依赖；默认离线。只有 --identify 才会调用外部 fpcalc 和
# AcoustID。指纹识别只回答「像哪首歌」，不回答「有没有授权」；授权仍以文件
# 内标签、sidecar、素材台账里明写的许可为准，认不出就是 UNKNOWN。
#
# 能扫什么：
#   录音：mp3 / wav / flac / ogg / opus / m4a / aac / aiff / wma
#   乐谱：mid / midi（读 Standard MIDI File 的版权/标题 meta 事件）
#   音色库：sf2（读 RIFF INFO 的 ICOP/INAM/ISFT 等）
# 每个文件还会找同名 sidecar：<name>.license.json / .license.txt / .license
# 以及 <name>.LICENSE / .LICENSE.txt（.license.json 优先级最高）。
#
# 免责：音频/音乐的权利常分成「词曲（composition）」与「录音（master）」，
# 把音乐配进视频还要「同步许可（sync）」。工具只做风险筛查，不替代法务。

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac",
    ".aiff", ".aif", ".wma", ".mid", ".midi", ".sf2",
}
AUDIO_RECORDING_EXTS = {
    ".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac",
    ".aiff", ".aif", ".wma",
}
AUDIO_SIDECAR_SUFFIXES = (
    ".license.json", ".licence.json", ".license.txt", ".licence.txt",
    ".license", ".licence", ".LICENSE", ".LICENSE.txt", ".LICENCE",
)


def _synchsafe(b):
    if len(b) < 4:
        return 0
    return ((b[0] & 0x7F) << 21) | ((b[1] & 0x7F) << 14) | ((b[2] & 0x7F) << 7) | (b[3] & 0x7F)


def _decode_text(data):
    """ID3 文本帧：首字节是编码。返回去掉尾随 NUL 的字符串。"""
    if not data:
        return ""
    enc = data[0]
    b = data[1:]
    try:
        if enc == 0:
            s = b.decode("latin-1", "ignore")
        elif enc == 1:
            s = b.decode("utf-16", "ignore")
        elif enc == 2:
            s = b.decode("utf-16-be", "ignore")
        elif enc == 3:
            s = b.decode("utf-8", "ignore")
        else:
            s = b.decode("utf-8", "ignore")
    except Exception:
        s = ""
    return s.replace("\x00", "\x00").strip()


def _decode_bytes(data):
    """INFO / Vorbis 这类没有编码标记的字节串。"""
    if not data:
        return ""
    data = data.replace(b"\x00", b"").strip()
    if not data:
        return ""
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            return data.decode(enc).strip()
        except Exception:
            continue
    return ""


def _read_vlq(data, pos):
    """MIDI variable-length quantity；返回 (value, new_pos)。"""
    v = 0
    for _ in range(4):
        if pos >= len(data):
            return v, pos
        b = data[pos]
        pos += 1
        v = (v << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return v, pos


def _new_meta():
    return {
        "title": "", "artist": "", "album": "", "copyright": "",
        "license": "", "license_source": "", "license_priority": 0,
        "license_url": "", "source_url": "", "attribution": "",
        "isrc": "", "publisher": "", "duration": "", "comment": "",
        "encoder": "", "date": "", "raw": [],
    }


_FIELD_ALIASES = {
    # title
    "title": "title", "tit2": "title", "tt2": "title", "nam": "title",
    "inam": "title", "name": "title",
    # artist
    "artist": "artist", "tpe1": "artist", "tp1": "artist", "art": "artist",
    "iart": "artist",
    # album
    "album": "album", "talb": "album", "tal": "album", "alb": "album",
    # copyright
    "copyright": "copyright", "tcop": "copyright", "tcr": "copyright",
    "cpy": "copyright", "cprt": "copyright", "icop": "copyright", "cr": "copyright",
    # license
    "license": "license", "licence": "license", "licenseid": "license",
    "licenseexpression": "license", "spdx": "license", "rights": "license",
    "usage": "license",
    # license url
    "licenseurl": "license_url", "licenceurl": "license_url", "wcop": "license_url",
    "wcp": "license_url", "copyrighturl": "license_url",
    # source
    "source": "source_url", "sourceurl": "source_url", "origin": "source_url",
    "url": "source_url", "wxxx": "source_url", "woar": "source_url",
    "wx": "source_url",
    # attribution
    "attribution": "attribution", "credit": "attribution", "author": "attribution",
    "creator": "attribution", "wrt": "attribution", "composer": "attribution",
    "artistcredit": "attribution",
    # isrc
    "isrc": "isrc", "tsrc": "isrc", "trc": "isrc",
    # publisher
    "publisher": "publisher", "tpub": "publisher", "tbp": "publisher",
    "organization": "publisher", "org": "publisher", "iprd": "publisher",
    "product": "publisher",
    # duration
    "duration": "duration", "tlen": "duration", "length": "duration",
    # encoder
    "encoder": "encoder", "tsse": "encoder", "tss": "encoder", "too": "encoder",
    "isft": "encoder", "software": "encoder", "tool": "encoder",
    # comment
    "comment": "comment", "comm": "comment", "com": "comment", "cmt": "comment",
    "icmt": "comment", "description": "comment", "desc": "comment",
    "ldes": "comment", "abstract": "comment", "notes": "comment", "note": "comment",
    # date
    "date": "date", "year": "date", "icrd": "date", "tyer": "date",
    "tdrc": "date", "day": "date",
}


def _looks_license(value):
    if not value:
        return False
    low = norm(str(value))
    if re.match(r"^cc[\s\-_]", low) or re.search(r"\bcc0\b", low):
        return True
    if "creative commons" in low:
        return True
    if "creativecommons.org" in low:
        return True
    for k in ("license", "licence", "all rights reserved", "保留所有权利",
              "royalty", "public domain", "公有领域", "免版税"):
        if k in low:
            return True
    return False


def _put(meta, field, value, source):
    if value is None:
        return
    v = str(value).replace("\x00", "").strip()
    if not v:
        return
    meta["raw"].append((source, field, v))
    if field in ("title", "artist", "album", "copyright", "license_url",
                 "source_url", "attribution", "isrc", "publisher", "duration",
                 "comment", "encoder", "date"):
        if not meta.get(field):
            meta[field] = v


def _maybe_license(meta, value, source, priority=1, force=False):
    if not value:
        return
    v = str(value).replace("\x00", "").strip()
    if not v:
        return
    if not force and not _looks_license(v):
        return
    if priority >= meta.get("license_priority", 0):
        meta["license"] = v
        meta["license_source"] = source
        meta["license_priority"] = priority


def _apply_kv(meta, key, value, source, priority=1):
    k = re.sub(r"[^a-z0-9]+", "", (key or "").lower())
    if not k:
        return
    field = _FIELD_ALIASES.get(k)
    if not field:
        # 未知字段：只有看起来像许可时才收，避免把普通注释当授权
        _maybe_license(meta, value, source, priority=priority)
        return
    if field == "copyright":
        _put(meta, "copyright", value, source)
        _maybe_license(meta, value, source, priority=1)
    elif field == "license":
        _maybe_license(meta, value, source, priority=priority + 1, force=True)
    elif field == "comment":
        _put(meta, "comment", value, source)
        _maybe_license(meta, value, source, priority=1)
    elif field == "attribution":
        _put(meta, "attribution", value, source)
        if not meta.get("artist"):
            _put(meta, "artist", value, source)
    else:
        _put(meta, field, value, source)


# ---------------- ID3v2 / ID3v1 ----------------
def _handle_id3_frame(fid, frame, meta, source):
    fid = (fid or "").upper()
    if fid in ("TXXX", "TXX"):
        s = _decode_text(frame)
        parts = s.split("\x00")
        desc = parts[0].strip() if parts else ""
        val = parts[1].strip() if len(parts) > 1 else ""
        if desc:
            _apply_kv(meta, desc, val, source, priority=2)
        elif val:
            _maybe_license(meta, val, source, priority=2)
        return
    if fid in ("WXXX", "WXX"):
        s = _decode_text(frame)
        parts = s.split("\x00")
        desc = parts[0].strip() if parts else ""
        url = parts[-1].strip() if parts else ""
        if "licen" in desc.lower():
            _put(meta, "license_url", url, source)
        elif url:
            _put(meta, "source_url", url, source)
        return
    if fid in ("COMM", "COM"):
        s = _decode_text(frame)
        parts = s.split("\x00")
        text = parts[-1].strip() if parts else ""
        if text:
            _put(meta, "comment", text, source)
            _maybe_license(meta, text, source, priority=1)
        return
    if fid in ("APIC", "GEOB", "PRIV", "UFID", "MCDI", "PCNT", "POPM",
               "RVA2", "EQU2", "SYLT", "USLT", "RGAD", "TIPL", "TMCL"):
        return
    if fid.startswith("T"):
        s = _decode_text(frame)
        if s:
            _apply_kv(meta, fid, s, source, priority=1)
        return
    if fid.startswith("W"):
        s = _decode_text(frame)
        if s:
            _apply_kv(meta, fid, s, source, priority=1)


def parse_id3v2_bytes(data, meta, source="ID3v2"):
    if len(data) < 10 or data[:3] != b"ID3":
        return False
    ver = data[3]
    flags = data[5]
    size = _synchsafe(data[6:10])
    body = data[10:10 + size]
    if flags & 0x80:
        body = body.replace(b"\xff\x00", b"\xff")
    pos = 0
    if flags & 0x40 and len(body) >= 4:
        ext = int.from_bytes(body[:4], "big") if ver == 3 else _synchsafe(body[:4])
        pos = ext + (4 if ver == 3 else 0)
    while pos + (6 if ver == 2 else 10) <= len(body):
        if ver == 2:
            fid = body[pos:pos + 3]
            fsize = int.from_bytes(body[pos + 3:pos + 6], "big")
            fflags = 0
            pos += 6
        else:
            fid = body[pos:pos + 4]
            fsize = _synchsafe(body[pos + 4:pos + 8]) if ver == 4 else int.from_bytes(
                body[pos + 4:pos + 8], "big")
            fflags = int.from_bytes(body[pos + 8:pos + 10], "big")
            pos += 10
        if not fid or fid[0] == 0 or fsize <= 0 or pos + fsize > len(body):
            break
        frame = body[pos:pos + fsize]
        pos += fsize
        if fflags & 0x0002:
            frame = frame.replace(b"\xff\x00", b"\xff")
        _handle_id3_frame(fid.decode("latin-1"), frame, meta, source)
    return True


def parse_id3v1(path, meta, source="ID3v1"):
    try:
        with open(path, "rb") as f:
            f.seek(-128, 2)
            b = f.read(128)
    except OSError:
        return
    if len(b) != 128 or b[:3] != b"TAG":
        return
    _put(meta, "title", b[3:33].split(b"\x00")[0].decode("latin-1", "ignore"), source)
    _put(meta, "artist", b[33:63].split(b"\x00")[0].decode("latin-1", "ignore"), source)
    _put(meta, "album", b[63:93].split(b"\x00")[0].decode("latin-1", "ignore"), source)


def parse_mp3(path, meta):
    with open(path, "rb") as f:
        head = f.read(10)
        if head[:3] == b"ID3":
            total = 10 + _synchsafe(head[6:10])
            f.seek(0)
            data = f.read(min(total + 10, 8 * 1024 * 1024))
            parse_id3v2_bytes(data, meta, "ID3v2")
    if not meta.get("title") or not meta.get("artist"):
        parse_id3v1(path, meta)


# ---------------- Vorbis comment / FLAC / Ogg ----------------
def parse_vorbis_comment_bytes(data, meta, source="Vorbis"):
    if len(data) < 8:
        return False
    pos = 0
    vlen = int.from_bytes(data[pos:pos + 4], "little")
    pos += 4
    if vlen > len(data):
        return False
    pos += vlen
    if pos + 4 > len(data):
        return False
    count = int.from_bytes(data[pos:pos + 4], "little")
    pos += 4
    for _ in range(min(count, 100000)):
        if pos + 4 > len(data):
            break
        clen = int.from_bytes(data[pos:pos + 4], "little")
        pos += 4
        if clen > len(data) - pos:
            break
        item = data[pos:pos + clen].decode("utf-8", "ignore")
        pos += clen
        if "=" in item:
            k, v = item.split("=", 1)
            _apply_kv(meta, k, v, source, priority=1)
    return True


def parse_flac(path, meta, source="Vorbis(FLAC)"):
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"fLaC":
                return
            while True:
                hdr = f.read(4)
                if len(hdr) < 4:
                    return
                last = bool(hdr[0] & 0x80)
                typ = hdr[0] & 0x7F
                length = int.from_bytes(hdr[1:4], "big")
                if typ == 4:
                    data = f.read(min(length, 4 * 1024 * 1024))
                    parse_vorbis_comment_bytes(data, meta, source)
                    return
                f.seek(length, 1)
                if last:
                    return
    except OSError:
        return


def parse_ogg(path, meta):
    try:
        with open(path, "rb") as f:
            data = f.read(512 * 1024)
    except OSError:
        return
    for marker, src in ((b"\x03vorbis", "Vorbis(Ogg)"), (b"OpusTags", "Opus(Ogg)")):
        i = data.find(marker)
        if i >= 0:
            parse_vorbis_comment_bytes(data[i + len(marker):], meta, src)
            return


# ---------------- MP4 / M4A ----------------
def _decode_mp4_text(payload):
    if not payload:
        return ""
    try:
        return payload.decode("utf-8").replace("\x00", "").strip()
    except Exception:
        try:
            return payload.decode("utf-16-be", "ignore").replace("\x00", "").strip()
        except Exception:
            return ""


def _parse_ilst(data, start, end, meta, source):
    pos = start
    while pos + 8 <= end:
        size = int.from_bytes(data[pos:pos + 4], "big")
        typ = data[pos + 4:pos + 8]
        hdr = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = int.from_bytes(data[pos + 8:pos + 16], "big")
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            break
        p = pos + hdr
        item_end = pos + size
        if typ in (b"mean", b"name"):
            pos += size
            continue
        while p + 8 <= item_end:
            ssize = int.from_bytes(data[p:p + 4], "big")
            styp = data[p + 4:p + 8]
            if ssize < 8 or p + ssize > item_end:
                break
            if styp == b"data":
                d = data[p + 8:p + ssize]
                if len(d) >= 8:
                    dtype = int.from_bytes(d[:4], "big")
                    payload = d[8:]
                    if dtype == 2:
                        text = payload.decode("utf-16-be", "ignore").replace("\x00", "").strip()
                    else:
                        text = _decode_mp4_text(payload)
                    if text:
                        _apply_kv(meta, typ.decode("latin-1", "ignore"), text, source, priority=1)
            p += ssize
        pos += size


def parse_mp4_moov_bytes(data, meta, source="MP4"):
    def walk(start, end, depth=0):
        if depth > 8:
            return
        pos = start
        while pos + 8 <= end:
            size = int.from_bytes(data[pos:pos + 4], "big")
            typ = data[pos + 4:pos + 8]
            hdr = 8
            if size == 1:
                if pos + 16 > end:
                    break
                size = int.from_bytes(data[pos + 8:pos + 16], "big")
                hdr = 16
            elif size == 0:
                size = end - pos
            if size < hdr or pos + size > end:
                break
            body = pos + hdr
            body_end = pos + size
            if typ in (b"moov", b"udta", b"trak", b"mdia", b"minf", b"stbl"):
                walk(body, body_end, depth + 1)
            elif typ == b"meta":
                walk(body + 4, body_end, depth + 1)
            elif typ == b"ilst":
                _parse_ilst(data, body, body_end, meta, source)
            pos += size
    walk(0, len(data))


def parse_mp4(path, meta):
    try:
        total = os.path.getsize(path)
        with open(path, "rb") as f:
            pos = 0
            while pos + 8 <= total:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                size = int.from_bytes(hdr[:4], "big")
                typ = hdr[4:8]
                hdr_len = 8
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = int.from_bytes(ext, "big")
                    hdr_len = 16
                elif size == 0:
                    size = total - pos
                if size < hdr_len:
                    break
                if typ == b"moov":
                    f.seek(pos + hdr_len)
                    data = f.read(min(size - hdr_len, 32 * 1024 * 1024))
                    parse_mp4_moov_bytes(data, meta)
                    return
                pos += size
    except OSError:
        return


# ---------------- RIFF (WAV / SF2) / AIFF ----------------
def parse_riff_info_bytes(data, meta, source, endian="little"):
    pos = 0
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        csize = int.from_bytes(data[pos + 4:pos + 8], endian)
        if csize < 0 or pos + 8 + csize > len(data):
            break
        val = data[pos + 8:pos + 8 + csize]
        _apply_kv(meta, cid.decode("latin-1", "ignore"), _decode_bytes(val), source, priority=1)
        pos += 8 + csize + (csize & 1)


def parse_wav(path, meta, source="RIFF/WAV"):
    try:
        total = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                return
            pos = 12
            while pos + 8 <= total:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                cid = hdr[:4]
                csize = int.from_bytes(hdr[4:8], "little")
                data_start = pos + 8
                if cid == b"LIST":
                    f.seek(data_start)
                    typ = f.read(4)
                    if typ == b"INFO":
                        f.seek(data_start + 4)
                        data = f.read(min(max(csize - 4, 0), 4 * 1024 * 1024))
                        parse_riff_info_bytes(data, meta, source)
                elif cid == b"id3 ":
                    f.seek(data_start)
                    data = f.read(min(csize, 4 * 1024 * 1024))
                    parse_id3v2_bytes(data, meta, "ID3v2(WAV)")
                pos = data_start + csize + (csize & 1)
    except OSError:
        return


def parse_aiff(path, meta, source="AIFF"):
    try:
        total = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] != b"FORM" or head[8:12] not in (b"AIFF", b"AIFC"):
                return
            pos = 12
            while pos + 8 <= total:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                cid = hdr[:4]
                csize = int.from_bytes(hdr[4:8], "big")
                data_start = pos + 8
                if cid in (b"NAME", b"AUTH", b"(c) ", b"ANNO"):
                    f.seek(data_start)
                    data = f.read(min(csize, 1024 * 1024))
                    text = _decode_bytes(data)
                    if cid == b"NAME":
                        _apply_kv(meta, "title", text, source)
                    elif cid == b"AUTH":
                        _apply_kv(meta, "author", text, source)
                    elif cid == b"(c) ":
                        _apply_kv(meta, "copyright", text, source)
                    else:
                        _apply_kv(meta, "comment", text, source)
                elif cid == b"ID3 ":
                    f.seek(data_start)
                    data = f.read(min(csize, 4 * 1024 * 1024))
                    parse_id3v2_bytes(data, meta, "ID3v2(AIFF)")
                pos = data_start + csize + (csize & 1)
    except OSError:
        return


# ---------------- MIDI / SoundFont ----------------
def parse_midi_bytes(data, meta, source="MIDI"):
    if len(data) < 14 or data[:4] != b"MThd":
        return False
    hlen = int.from_bytes(data[4:8], "big")
    if hlen < 6:
        return False
    ntrks = int.from_bytes(data[10:12], "big")
    pos = 8 + hlen
    for _ in range(min(ntrks, 1000)):
        if pos + 8 > len(data):
            break
        if data[pos:pos + 4] != b"MTrk":
            # 跳到下一个 MTrk
            nxt = data.find(b"MTrk", pos + 1)
            if nxt < 0:
                break
            pos = nxt
            if pos + 8 > len(data):
                break
        tlen = int.from_bytes(data[pos + 4:pos + 8], "big")
        track_start = pos + 8
        track_end = min(track_start + tlen, len(data))
        p = track_start
        running = None
        while p < track_end:
            _delta, p = _read_vlq(data, p)
            if p >= track_end:
                break
            status = data[p]
            p += 1
            if status == 0xFF:
                if p >= track_end:
                    break
                mtype = data[p]
                p += 1
                length, p = _read_vlq(data, p)
                payload = data[p:p + length]
                p += length
                text = payload.decode("latin-1", "ignore").replace("\x00", "").strip()
                if mtype == 0x2F:
                    break
                if text and mtype in (0x01, 0x02, 0x03, 0x04, 0x05, 0x06,
                                     0x07, 0x08, 0x09):
                    key = {0x01: "text", 0x02: "copyright", 0x03: "title",
                           0x04: "instrument", 0x05: "lyric", 0x06: "marker",
                           0x07: "cue", 0x08: "program", 0x09: "device"}[mtype]
                    if key == "copyright":
                        _apply_kv(meta, "copyright", text, source)
                    elif key == "title":
                        _apply_kv(meta, "title", text, source)
                    else:
                        _apply_kv(meta, key if key in ("text",) else "comment", text, source)
                continue
            if status in (0xF0, 0xF7):
                length, p = _read_vlq(data, p)
                p += length
                continue
            if status & 0x80:
                running = status
                hi = status & 0xF0
                p += 1 if hi in (0xC0, 0xD0) else 2
            else:
                if running is None:
                    break
                hi = running & 0xF0
                p += (0 if hi in (0xC0, 0xD0) else 1)
        pos = track_end
    return True


def parse_midi_file(path, meta, source="MIDI"):
    try:
        with open(path, "rb") as f:
            data = f.read(8 * 1024 * 1024)
    except OSError:
        return
    parse_midi_bytes(data, meta, source)


def parse_sf2(path, meta, source="SF2"):
    try:
        total = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] != b"RIFF" or head[8:12] != b"sfbk":
                return
            pos = 12
            while pos + 8 <= total:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                cid = hdr[:4]
                csize = int.from_bytes(hdr[4:8], "little")
                data_start = pos + 8
                if cid == b"LIST":
                    f.seek(data_start)
                    typ = f.read(4)
                    if typ == b"INFO":
                        f.seek(data_start + 4)
                        data = f.read(min(max(csize - 4, 0), 4 * 1024 * 1024))
                        parse_riff_info_bytes(data, meta, source)
                        return
                pos = data_start + csize + (csize & 1)
    except OSError:
        return


def read_audio_meta(path):
    ext = os.path.splitext(path)[1].lower()
    meta = _new_meta()
    try:
        if ext == ".mp3":
            parse_mp3(path, meta)
        elif ext == ".wav":
            parse_wav(path, meta)
        elif ext == ".flac":
            parse_flac(path, meta)
        elif ext in (".ogg", ".oga", ".opus"):
            parse_ogg(path, meta)
        elif ext in (".m4a", ".aac"):
            parse_mp4(path, meta)
        elif ext in (".aiff", ".aif"):
            parse_aiff(path, meta)
        elif ext in (".mid", ".midi"):
            parse_midi_file(path, meta)
        elif ext == ".sf2":
            parse_sf2(path, meta)
    except Exception:
        pass
    return meta


# ---------------- sidecar ----------------
def _load_sidecar_meta(path):
    """返回 (meta, source_name)；没找到返回 (None, "")。"""
    stem, _ = os.path.splitext(path)
    for suffix in AUDIO_SIDECAR_SUFFIXES:
        cand = stem + suffix
        if not os.path.isfile(cand):
            continue
        meta = _new_meta()
        src = "sidecar:" + os.path.basename(cand)
        if cand.lower().endswith(".json"):
            try:
                with open(cand, "r", encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:
                d = None
            if isinstance(d, dict):
                for k, v in d.items():
                    if isinstance(v, (str, int, float)):
                        _apply_kv(meta, str(k), str(v), src, priority=3)
                return meta, src
        else:
            try:
                text = open(cand, "r", encoding="utf-8", errors="replace").read(200000)
            except OSError:
                text = ""
            if text.strip():
                any_kv = False
                for line in text.splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if ":" in line:
                        k, v = line.split(":", 1)
                        if re.sub(r"[^a-z0-9]+", "", k.lower()) in _FIELD_ALIASES:
                            _apply_kv(meta, k, v.strip().strip('"'), src, priority=3)
                            any_kv = True
                if not any_kv and _looks_license(text):
                    _maybe_license(meta, text.strip(), src, priority=4, force=True)
                return meta, src
    return None, ""


# ---------------- 许可归一化 ----------------
def normalize_audio_license(raw, policy):
    """把音频标签/sidecar 里的许可写法收敛成 policy id；认不出返回 None。"""
    if not raw:
        return None
    s = str(raw).strip()
    low = norm(s)
    # 1) Creative Commons URL
    m = re.search(r"creativecommons\.org/(?:licenses|publicdomain)/([a-z\-]+)(?:/([0-9.]+))?", low)
    if m:
        key = m.group(1)
        ver = m.group(2) or "4.0"
        base = {
            "by": "CC-BY-4.0", "by-sa": "CC-BY-SA-4.0", "by-nc": "CC-BY-NC-4.0",
            "by-nd": "CC-BY-ND-4.0", "by-nc-sa": "CC-BY-NC-SA-4.0",
            "by-nc-nd": "CC-BY-NC-ND-4.0", "zero": "CC0-1.0",
        }.get(key)
        if base:
            if key == "zero":
                return "CC0-1.0"
            return re.sub(r"-4\.0$", "-" + ver, base)
    # 2) 明确短语
    if "all rights reserved" in low or "保留所有权利" in low:
        return "All-Rights-Reserved"
    if "royalty" in low or "免版税" in low:
        return "Royalty-Free"
    if "public domain" in low or "公有领域" in low:
        return "Public-Domain"
    if re.search(r"\bcc0\b", low) or "creative commons zero" in low:
        return "CC0-1.0"
    # 3) 直接别名（policy.audio.license_aliases）
    if low in policy.audio_aliases:
        return policy.audio_aliases[low]
    # 4) 去掉常见前缀后再试
    s2 = re.sub(r"^(licensed\s+under|license[d]?|licence[d]?|rights|usage)\s*[:\-]\s*",
                "", s, flags=re.I).strip()
    cid = canon_id(s2)
    cls, _ = policy.info(cid, audio=True)
    if cls != "unknown":
        return cid
    # 5) 整句 Creative Commons 文本
    spdx, _ = sniff_text(s2)
    if spdx:
        cls, _ = policy.info(spdx, audio=True)
        if cls != "unknown":
            return spdx
    # 6) 句子里夹着 CC BY...
    m = re.search(r"cc[\s_\-]*by(?:[\s_\-]+(?:nc|nd|sa))*[\s_\-]*[34]\.[0-9]", low)
    if m:
        cid = canon_id(m.group(0).upper())
        cls, _ = policy.info(cid, audio=True)
        if cls != "unknown":
            return cid
    # 7) 平台/厂商自定义条款：能命中 policy 的自定义模式就保留原文
    cls, _ = policy.info(s, audio=True)
    if cls != "unknown":
        return s
    return None


# ---------------- 素材对象 ----------------
class AudioAsset:
    __slots__ = (
        "relpath", "kind", "title", "artist", "album", "license_id", "license_raw",
        "license_source", "license_url", "source_url", "attribution", "copyright",
        "isrc", "publisher", "duration", "identified", "identify_note",
        "identify_score", "mbid", "identified_title", "identified_artist",
        "sha256", "size", "notes", "license_note",
    )

    def __init__(self, relpath, kind):
        self.relpath = relpath
        self.kind = kind
        self.title = ""
        self.artist = ""
        self.album = ""
        self.license_id = None
        self.license_raw = ""
        self.license_source = ""
        self.license_url = ""
        self.source_url = ""
        self.attribution = ""
        self.copyright = ""
        self.isrc = ""
        self.publisher = ""
        self.duration = ""
        self.identified = False
        self.identify_note = ""
        self.identify_score = None
        self.mbid = ""
        self.identified_title = ""
        self.identified_artist = ""
        self.sha256 = ""
        self.size = 0
        self.notes = []
        self.license_note = ""

    def display_name(self):
        if self.title and self.artist:
            return f"{self.artist} - {self.title}"
        return self.title or os.path.basename(self.relpath)

    def key(self):
        return ("audio", self.relpath)

    def to_json(self):
        return {
            "path": self.relpath, "kind": self.kind,
            "title": self.title, "artist": self.artist, "album": self.album,
            "license": self.license_id, "license_raw": self.license_raw,
            "license_source": self.license_source, "license_url": self.license_url,
            "source_url": self.source_url, "attribution": self.attribution,
            "copyright": self.copyright, "isrc": self.isrc, "publisher": self.publisher,
            "duration": self.duration, "identified": self.identified,
            "identify": {
                "service": "acoustid", "score": self.identify_score,
                "title": self.identified_title, "artist": self.identified_artist,
                "recording_id": self.mbid,
            } if self.identified else None,
            "identify_note": self.identify_note,
            "sha256": self.sha256, "size": self.size,
            "notes": list(self.notes),
        }


def _file_sha256(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                b = f.read(1024 * 1024)
                if not b:
                    break
                h.update(b)
    except OSError:
        return ""
    return h.hexdigest()


def _attribution_present(asset):
    who = asset.attribution or asset.artist
    where = asset.source_url or asset.license_url
    return bool(who and where)


def _license_requires_attribution(lic, policy):
    if not lic:
        return False
    cls, note = policy.info(lic, audio=True)
    if lic.upper().startswith("CC-BY"):
        return True
    return any(k in (note or "") for k in ("署名", "NOTICE", "版权声明", "保留版权"))


def _suggest_attribution(asset):
    parts = []
    if asset.title:
        parts.append(f"「{asset.title}」")
    if asset.artist:
        parts.append(f"by {asset.artist}")
    if asset.source_url:
        parts.append(f"来源：{asset.source_url}")
    if asset.license_id:
        parts.append(f"许可：{asset.license_id}")
    return "，".join(parts)


def inspect_audio(path, root, policy):
    rel = os.path.relpath(path, root)
    ext = os.path.splitext(path)[1].lower()
    kind = "soundfont" if ext == ".sf2" else ("midi" if ext in (".mid", ".midi") else "audio")
    asset = AudioAsset(rel, kind)
    meta = read_audio_meta(path)
    side, side_src = _load_sidecar_meta(path)

    def pick(field):
        if side and side.get(field):
            return side[field]
        return meta.get(field, "") or ""

    def pick_license():
        if side and side.get("license"):
            return side["license"], side.get("license_source") or side_src
        return meta.get("license", ""), meta.get("license_source", "")

    asset.title = pick("title")
    asset.artist = pick("artist")
    asset.album = pick("album")
    asset.copyright = pick("copyright")
    asset.isrc = pick("isrc")
    asset.publisher = pick("publisher")
    asset.duration = pick("duration")
    asset.license_url = pick("license_url")
    asset.source_url = pick("source_url")
    asset.attribution = pick("attribution")

    raw, src = pick_license()
    # 没有显式 license 字段时，看看 license_url / source_url 是不是 CC 许可页
    if not raw and asset.license_url:
        raw, src = asset.license_url, "license_url"
    if not raw and asset.source_url and "creativecommons.org" in asset.source_url:
        raw, src = asset.source_url, "source_url"
    # 再退到内嵌版权声明里找「All rights reserved」/「CC」等线索
    if not raw and asset.copyright and _looks_license(asset.copyright):
        raw, src = asset.copyright, "copyright 字段"
    asset.license_raw = raw
    asset.license_source = src if raw else ""
    if raw:
        lid = normalize_audio_license(raw, policy)
        if lid is None:
            lid = raw.strip() if _looks_license(raw) else None
        asset.license_id = lid
        if lid is None:
            asset.license_note = "有许可字段但无法归一到已知许可，按 UNKNOWN 处理"
    else:
        asset.license_id = None
    if asset.kind in ("midi", "soundfont") and not asset.license_id:
        asset.notes.append("没有明示许可：MIDI/音色库的授权要看来源与采样条款，不能默认当免费")
    if asset.copyright and not asset.license_id:
        asset.notes.append("只找到版权声明、没有许可条款：默认保留所有权利")
    asset.size = os.path.getsize(path) if os.path.exists(path) else 0
    asset.sha256 = _file_sha256(path)
    return asset


def _parse_acoustid_response(resp):
    if not isinstance(resp, dict) or resp.get("status") != "ok":
        msg = (resp or {}).get("error", {}).get("message") if isinstance(resp, dict) else ""
        return None, msg or "AcoustID 返回非 ok"
    results = resp.get("results") or []
    best = None
    for r in results:
        score = r.get("score") or 0
        if best is None or score > best.get("score", 0):
            best = r
    if not best:
        return None, ""
    recs = best.get("recordings") or []
    if not recs:
        return None, ""
    rec = recs[0]
    artists = ", ".join(a.get("name", "") for a in (rec.get("artists") or []) if a.get("name"))
    return {
        "score": best.get("score"),
        "title": rec.get("title") or "",
        "artist": artists,
        "recording_id": rec.get("id") or "",
    }, ""


def _acoustid_lookup(client_key, user_key, duration, fingerprint, timeout=30):
    params = {
        "client": client_key,
        "meta": "recordings+releasegroups",
        "duration": str(int(round(float(duration)))),
        "fingerprint": fingerprint,
    }
    if user_key:
        params["user"] = user_key
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        "https://api.acoustid.org/v2/lookup", data=body,
        headers={"User-Agent": f"license-compliance/{TOOL_VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            return {"status": "error", "error": {"message": f"HTTP {e.code}"}}
    except Exception as e:
        return {"status": "error", "error": {"message": str(e)[:200]}}


def identify_audio(asset, path, fpcalc, client_key, user_key):
    try:
        r = subprocess.run([fpcalc, "-json", path], capture_output=True, text=True,
                           timeout=120)
    except FileNotFoundError:
        asset.identify_note = f"找不到 fpcalc：{fpcalc}"
        return
    except subprocess.TimeoutExpired:
        asset.identify_note = "fpcalc 超时"
        return
    except Exception as e:
        asset.identify_note = f"fpcalc 失败：{str(e)[:120]}"
        return
    if r.returncode != 0:
        asset.identify_note = (r.stderr or r.stdout or "fpcalc 返回非 0").strip()[:200]
        return
    try:
        d = json.loads(r.stdout)
    except Exception:
        asset.identify_note = "fpcalc 输出不是 JSON"
        return
    duration = d.get("duration")
    fp = d.get("fingerprint")
    if not fp:
        asset.identify_note = "fpcalc 没有返回指纹"
        return
    if duration:
        asset.duration = str(duration)
    resp = _acoustid_lookup(client_key, user_key, duration or 0, fp)
    hit, note = _parse_acoustid_response(resp)
    if not hit:
        asset.identified = False
        asset.identify_note = note or "AcoustID 未命中（曲库可能未收录）"
        return
    asset.identified = True
    asset.identify_score = hit.get("score")
    asset.identified_title = hit.get("title") or ""
    asset.identified_artist = hit.get("artist") or ""
    asset.mbid = hit.get("recording_id") or ""
    asset.identify_note = f"AcoustID 命中：{asset.identified_artist} - {asset.identified_title}（{asset.identify_score}）"


def collect_audio(root, cfg, log, policy, identify=False, fpcalc="fpcalc",
                  client_key="", user_key="", should_identify=None):
    audio_cfg = cfg.get("audio") or {}
    exts = set(audio_cfg.get("extensions") or AUDIO_EXTENSIONS)
    max_files = int(audio_cfg.get("max_files") or 5000)
    skip = set(cfg["rules"].get("skip_dir_names") or [])
    assets = []
    truncated = False
    for dirpath, dirnames, filenames in os.walk(root):
        depth = dirpath[len(root):].count(os.sep)
        if depth > cfg.get("max_depth", 6):
            dirnames[:] = []
            continue
        dirnames[:] = sorted(d for d in dirnames if d not in skip)
        for fn in sorted(filenames):
            ext = os.path.splitext(fn)[1].lower()
            if ext not in exts:
                continue
            if len(assets) >= max_files:
                truncated = True
                break
            path = os.path.join(dirpath, fn)
            asset = inspect_audio(path, root, policy)
            if identify and asset.kind == "audio" and (should_identify is None or should_identify(asset)):
                identify_audio(asset, path, fpcalc, client_key, user_key)
                if asset.identified:
                    log(f"AcoustID：{asset.relpath} → {asset.identified_artist} - {asset.identified_title}")
                elif asset.identify_note:
                    log(f"AcoustID：{asset.relpath} → {asset.identify_note}")
            assets.append(asset)
        if truncated:
            break
    if truncated:
        log(f"音频素材超过上限 {max_files}，只扫了前 {len(assets)} 个；可用 policy.json audio.max_files 调整")
    if not assets:
        log("未找到音频/音乐素材（--audio）；这不等于项目里没有，检查扩展名与目录")
    return assets


def evaluate_audio(asset, policy, mode, cfg):
    dep = Dep(asset.display_name(), "", asset.license_id or "NOASSERTION",
              asset.license_source or "—", asset.kind, asset.relpath, "")
    v = evaluate(dep, policy, mode, None, cfg, audio=True)
    notes = list(asset.notes)
    if v.get("note"):
        notes.insert(0, v["note"])
    if asset.license_id and _license_requires_attribution(asset.license_id, policy):
        if _attribution_present(asset):
            notes.append("署名信息：" + _suggest_attribution(asset))
        else:
            notes.append("许可要求署名，但缺少作者/来源/许可链接；补齐后才能发布")
            if v["verdict"] == OK:
                v["verdict"] = ATTENTION
    if asset.license_note:
        notes.append(asset.license_note)
    if asset.identified:
        notes.append(f"识别结果（仅供参考）：{asset.identified_artist} - {asset.identified_title}；识别≠授权")
    elif asset.identify_note:
        notes.append(asset.identify_note)
    if asset.license_id is None:
        notes.append("未发现明确许可：按 UNKNOWN 处理，不能默认当合规")
    if mode in ("distribute", "service"):
        # CC0 / 公有领域不需要再谈同步许可；其余（含 CC-BY、平台条款、未知）都提示
        cls = "unknown"
        if asset.license_id:
            cls, _ = policy.info(asset.license_id, audio=True)
        if cls != "public-domain":
            notes.append("发布含音乐的视频/音频通常还要同步许可（词曲 + 录音）；被 Content ID 认领时另需处理")
    if asset.kind == "soundfont":
        notes.append("音色库/采样的授权取决于采样来源与分发条款；内嵌版权声明不等于许可")
    if asset.kind == "midi":
        notes.append("MIDI 可能同时涉及作曲、编曲与音色库；内嵌版权文本只是线索")
    v["audio_notes"] = notes
    return v


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------
SEV_ICON = {VIOLATION: "⛔", ATTENTION: "⚠️", UNKNOWN: "❓", OK: "✅"}


def emit_third_party(project, mode, project_lic, deps, verdicts, policy):
    """
    生成 THIRD-PARTY 归属声明草稿。

    为什么要自动生成：几乎每个项目都缺这份文件，而它恰恰是分发义务里
    最容易被漏掉、又最好补的一项（补上就能把一类 VIOLATION 消掉）。
    草稿只列"需要归属"的组件；纯宽松协议且未被改动的依赖统一折叠成一段说明，
    否则一个 1000 依赖的项目会生成一本没人看的书。
    """
    now = time.strftime("%Y-%m-%d")
    name = os.path.basename(project.rstrip("/"))
    vendored = [d for d in deps if d.kind == "vendored"]
    needs = [d for d in deps
             if d.kind not in ("workspace", "issue")
             and verdicts[d.key()]["verdict"] in (ATTENTION, UNKNOWN, VIOLATION)]
    permissive = [d for d in deps
                  if d.kind not in ("workspace", "issue") and d not in needs]

    L = [f"# 第三方组件归属声明（THIRD-PARTY NOTICES）", "",
         f"项目：**{name}**　自身协议：{project_lic.get('spdx') or '（未声明）'}　"
         f"分发形态：`{mode}`", "",
         f"> 本文件由 `license-audit --emit-third-party` 于 {now} 生成，"
         "**是草稿**。发布前必须人工复核两项：", ">",
         "> 1. 「随包分发」清单要与实际交付物一致（多列无害，漏列违规）；",
         "> 2. 每个 copyleft 组件的**完整许可文本**要随产物一同提供（本文件只列出处，不放全文）。",
         ""]

    if vendored:
        L += ["## 一、随包分发的第三方二进制", "",
              "| 文件 | 协议 | 义务 | 位置 |", "|---|---|---|---|"]
        for d in vendored:
            L.append(f"| `{d.name}` | {d.expr} | {verdicts[d.key()]['note'] or '—'} | `{_short(d.path)}` |")
        L.append("")

    if needs:
        L += ["## 二、需要署名的依赖（copyleft / 自定义 / 待确认）", "",
              "| 组件 | 版本 | 协议 | 来源 | 义务 |", "|---|---|---|---|---|"]
        for d in sorted(needs, key=lambda x: (x.name.lower(), x.version or "")):
            L.append(f"| `{d.name}` | {d.version or '-'} | {d.expr} | {d.source} | "
                     f"{verdicts[d.key()]['note'] or '人工确认'} |")
        L.append("")

    L += ["## 三、其余依赖", "",
          f"另有 {len(permissive)} 个 MIT / Apache-2.0 / BSD / ISC 等宽松协议组件未逐条列出。",
          "它们的许可文本随各自包体一同分发（`node_modules/<pkg>/LICENSE*`），"
          "本项目在分发时须保留这些文件，不得删除。", ""]
    L += ["## 四、许可全文获取", "",
          "- Apache-2.0：<https://www.apache.org/licenses/LICENSE-2.0>",
          "- LGPL-2.1：<https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html>",
          "- LGPL-3.0：<https://www.gnu.org/licenses/lgpl-3.0.html>",
          "- GPL-3.0：<https://www.gnu.org/licenses/gpl-3.0.html>",
          "- MPL-2.0：<https://www.mozilla.org/MPL/2.0/>",
          "- 7-Zip（LGPL + unRAR 限制）：见 `License.txt` 与 <https://www.7-zip.org/license.txt>",
          ""]
    L += ["---", "",
          "> 本文件是合规辅助产物，不构成法律意见。", ""]
    return "\n".join(L)


def build_report(project, policy, mode, project_lic, deps, verdicts, advisories,
                 attribution, cfg, demo, audio=None):
    audio = audio or []
    now = time.strftime("%Y-%m-%d %H:%M")
    buckets = OrderedDict((k, []) for k in (VIOLATION, UNKNOWN, ATTENTION, OK))
    for d in deps:
        buckets[verdicts[d.key()]["verdict"]].append(d)
    audio_buckets = OrderedDict((k, []) for k in (VIOLATION, UNKNOWN, ATTENTION, OK))
    for asset, v in audio:
        audio_buckets[v["verdict"]].append(asset)

    total = len(deps)
    L = []
    L.append(f"# 开源协议合规审计 —— {os.path.basename(project.rstrip('/'))}")
    L.append("")
    L.append(f"- 扫描时间：{now}")
    L.append(f"- 工具：license-audit {TOOL_VERSION}　策略：`{os.path.basename(policy.path)}` v{policy.p.get('version')}")
    L.append(f"- 分发形态：**{mode}** —— {policy.p.get('modes', {}).get(mode, '')}")
    L.append(f"- 项目路径：`{project}`")
    L.append(f"- 依赖/组件总数：{total}"
             + (f"（另有音频/音乐素材 {len(audio)} 个）" if audio else ""))
    L.append("")

    # 结论
    proj_cls, proj_note = policy.info(project_lic.get("spdx"))
    L.append("## 一、结论")
    L.append("")
    L.append("| 判定 | 数量 | 含义 |")
    L.append("|---|---|---|")
    L.append(f"| ⛔ 违规 | {len(buckets[VIOLATION])} | 当前分发形态下不可发布，必须换依赖或改形态 |")
    L.append(f"| ❓ 无法判定 | {len(buckets[UNKNOWN])} | 协议缺失/认不出，必须人工确认 |")
    L.append(f"| ⚠️ 需补义务 | {len(buckets[ATTENTION])} | 可以发布，但要附许可文本/源码/署名 |")
    L.append(f"| ✅ 通过 | {len(buckets[OK])} | 无附加义务 |")
    L.append("")
    if audio:
        L.append(f"> 音频/音乐素材另计 {len(audio)} 个：⛔ {len(audio_buckets[VIOLATION])} / "
                 f"❓ {len(audio_buckets[UNKNOWN])} / ⚠️ {len(audio_buckets[ATTENTION])} / "
                 f"✅ {len(audio_buckets[OK])}（详见文末「音频/音乐素材」）")
        L.append("")
    overall = VIOLATION if buckets[VIOLATION] else (UNKNOWN if buckets[UNKNOWN] else
                                                    (ATTENTION if buckets[ATTENTION] else OK))
    worst_audio = max((v["verdict"] for _, v in audio), key=lambda x: RANK[x], default=None)
    if worst_audio and RANK[worst_audio] > RANK[overall]:
        overall = worst_audio
    if not deps and not audio:
        # 空 ≠ 通过：没有可审对象时说清楚，别让"✅ OK"被当成"全部合规"
        L.append(f"**总体结论：{SEV_ICON[overall]} {overall}（无可审组件 —— 这只表示本次没有可判的对象，"
                 f"不等于第三方依赖全部合规）**")
    else:
        L.append(f"**总体结论：{SEV_ICON[overall]} {overall}**")
    L.append("")

    # 自身协议
    L.append("## 二、项目自身协议")
    L.append("")
    if project_lic.get("spdx"):
        L.append(f"- 识别结果：**{project_lic['spdx']}**（置信度 {project_lic.get('conf')}，来自 `{project_lic.get('file')}`）")
        L.append(f"- 类型：`{proj_cls}`")
        if proj_note:
            L.append(f"- 说明：{proj_note}")
    else:
        L.append("- ⛔ **没有找到 LICENSE 文件** —— 无协议 = 默认全保留版权，别人不能用、你也没法主张开源协作。发布前必须补。")
    L.append(f"- 第三方归属清单：`{attribution}`" if attribution else "- ⚠️ **没有 THIRD-PARTY / NOTICE 归属文件**")
    L.append("")

    # 违规
    if buckets[VIOLATION]:
        L.append("## 三、⛔ 违规项（必须处理）")
        L.append("")
        L.append("| 组件 | 版本 | 协议 | 来源 | 为什么不行 |")
        L.append("|---|---|---|---|---|")
        for d in buckets[VIOLATION]:
            v = verdicts[d.key()]
            L.append(f"| `{d.name}` | {d.version or '-'} | {d.expr} | {d.source} | {v['note'] or v['chosen']['ids'][0]['class']} |")
        L.append("")

    # 无法判定
    if buckets[UNKNOWN]:
        L.append("## 四、❓ 无法判定（必须人工确认）")
        L.append("")
        L.append("| 组件 | 版本 | 元数据里的写法 | 来源 | 位置 |")
        L.append("|---|---|---|---|---|")
        for d in buckets[UNKNOWN]:
            L.append(f"| `{d.name}` | {d.version or '-'} | `{d.expr}` | {d.source} | `{_short(d.path)}` |")
        L.append("")

    # 需补义务
    if buckets[ATTENTION]:
        L.append("## 五、⚠️ 需补义务（可发布，但有动作）")
        L.append("")
        L.append("| 组件 | 协议 | 需要做什么 |")
        L.append("|---|---|---|")
        for d in buckets[ATTENTION]:
            v = verdicts[d.key()]
            L.append(f"| `{d.name}` | {d.expr} | {v['note']} |")
        L.append("")

    # 分发生效的行动清单（去重）
    actions = OrderedDict()
    for d in deps:
        v = verdicts[d.key()]
        if v["verdict"] in (ATTENTION, VIOLATION):
            for item in v["chosen"]["ids"]:
                if item["note"] and item["action"] in (ATTENTION, VIOLATION):
                    actions.setdefault(item["note"], set()).add(item["license"])
    if actions:
        L.append("## 六、发布前动作清单（按义务去重）")
        L.append("")
        for i, (note, lics) in enumerate(actions.items(), 1):
            L.append(f"{i}. **{note}**　（涉及：{', '.join(sorted(lics))}）")
        L.append("")

    if advisories:
        L.append("## 七、未覆盖的部分（诚实声明）")
        L.append("")
        for a in advisories:
            L.append(f"- {a}")
        L.append("")

    # 全表
    L.append("## 附：依赖全表")
    L.append("")
    L.append("| 组件 | 版本 | 协议 | 判定 | 类型 |")
    L.append("|---|---|---|---|---|")
    for d in sorted(deps, key=lambda x: (RANK[verdicts[x.key()]["verdict"]] * -1, x.name)):
        v = verdicts[d.key()]["verdict"]
        L.append(f"| `{d.name}` | {d.version or '-'} | {d.expr} | {SEV_ICON[v]} {v} | {d.kind} |")
    L.append("")

    if audio:
        kind_label = {"audio": "音频", "midi": "MIDI", "soundfont": "音色库"}
        L.append("## 附：音频/音乐素材（--audio）")
        L.append("")
        L.append("| 文件 | 类型 | 标题/艺人 | 许可 | 证据 | 判定 | 说明 |")
        L.append("|---|---|---|---|---|---|---|")
        for asset, v in audio:
            lic = asset.license_id or "未声明"
            if not asset.license_id and asset.license_raw:
                lic = "未声明（" + _short(asset.license_raw, 40) + "）"
            title = asset.display_name()
            if asset.identified:
                title += f"　识别：{asset.identified_artist} - {asset.identified_title}（{asset.identify_score}）"
            note = "；".join(v.get("audio_notes", []))
            L.append(f"| `{_short(asset.relpath, 60)}` | {kind_label.get(asset.kind, asset.kind)} | "
                     f"{title} | {lic} | {asset.license_source or '—'} | "
                     f"{SEV_ICON[v['verdict']]} {v['verdict']} | {note} |")
        L.append("")
        audio_actions = OrderedDict()
        for asset, v in audio:
            if v["verdict"] in (ATTENTION, VIOLATION, UNKNOWN):
                for n in v.get("audio_notes", []):
                    if n.startswith(("署名信息：", "识别结果（仅供参考）")):
                        continue
                    audio_actions.setdefault(n, set()).add(asset.license_id or "未声明")
        if audio_actions:
            L.append("### 音频素材动作清单")
            L.append("")
            for i, (note, lics) in enumerate(audio_actions.items(), 1):
                L.append(f"{i}. **{note}**　（涉及：{', '.join(sorted(lics))}）")
            L.append("")
        L.append("> 识别只说明「像哪首歌」，不说明「有没有授权」；把音乐配进视频通常还要同步许可"
                 "（词曲 + 录音），并可能被 Content ID 认领。本表不构成法律意见。")
        L.append("")

    L.append("---")
    L.append("")
    L.append("> 本报告由启发式工具生成，**不构成法律意见**。协议识别置信度、SPDX 表达式判定、跨协议兼容性都可能出错；")
    L.append("> 发布前请对 ⛔/❓ 项逐条人工复核，必要时请法务过一遍。")
    return "\n".join(L), buckets, overall


# ---------------------------------------------------------------------------
# 出证：生成 LICENSE（发布前必须带的那份文件）
# ---------------------------------------------------------------------------
# 原则：**只搬权威全文，绝不自己编**。长文本用系统自带的那份（Debian/Ubuntu 的
# /usr/share/common-licenses/ 是逐字节校验过的官方文本）；短的（MIT/ISC/BSD）内置，
# 因为系统里没有。本机也没有的（AGPL/EPL 等）**拒绝生成**并给出官方地址 ——
# 生成一份错的协议全文，比没有协议文件危险得多。
EMIT_BUILTIN = {
    "MIT": """MIT License

Copyright (c) {year} {holder}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
""",
    "ISC": """ISC License

Copyright (c) {year} {holder}

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY
SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION
OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN
CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
""",
    "BSD-3-Clause": """BSD 3-Clause License

Copyright (c) {year}, {holder}

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
""",
    "BSD-2-Clause": """BSD 2-Clause License

Copyright (c) {year}, {holder}

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
""",
    "Unlicense": """This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or
distribute this software, either in source code form or as a compiled
binary, for any purpose, commercial or non-commercial, and by any
means.

In jurisdictions that recognize copyright laws, the author or authors
of this software dedicate any and all copyright interest in the
software to the public domain. We make this dedication for the benefit
of the public at large and to the detriment of our heirs and
successors. We intend this dedication to be an overt act of
relinquishment in perpetuity of all present and future rights to this
software under copyright law.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS BE LIABLE FOR ANY CLAIM, DAMAGES OR
OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,
ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
OTHER DEALINGS IN THE SOFTWARE.

For more information, please refer to <https://unlicense.org>
""",
}

# SPDX 名 → /usr/share/common-licenses/ 里的文件名（有则逐字节照搬）
EMIT_SYSTEM = {
    "Apache-2.0": "Apache-2.0",
    "GPL-2.0-only": "GPL-2", "GPL-2.0-or-later": "GPL-2", "GPL-2.0": "GPL-2",
    "GPL-3.0-only": "GPL-3", "GPL-3.0-or-later": "GPL-3", "GPL-3.0": "GPL-3",
    "LGPL-2.1-only": "LGPL-2.1", "LGPL-2.1-or-later": "LGPL-2.1", "LGPL-2.1": "LGPL-2.1",
    "LGPL-3.0-only": "LGPL-3", "LGPL-3.0-or-later": "LGPL-3", "LGPL-3.0": "LGPL-3",
    "MPL-2.0": "MPL-2.0",
    "CC0-1.0": "CC0-1.0",
    "Artistic-2.0": "Artistic",
}
SYSLIC_DIRS = ("/usr/share/common-licenses",)

# 生成不出来的：**绝不编**。给官方地址，让人自己下。
EMIT_URLS = {
    "AGPL-3.0-only": "https://www.gnu.org/licenses/agpl-3.0.txt",
    "AGPL-3.0-or-later": "https://www.gnu.org/licenses/agpl-3.0.txt",
    "AGPL-3.0": "https://www.gnu.org/licenses/agpl-3.0.txt",
    "EPL-2.0": "https://www.eclipse.org/legal/epl-2.0/epl-2.0.txt",
    "EUPL-1.2": "https://joinup.ec.europa.eu/sites/default/files/custom-page/attachment/2020-03/EUPL-1.2%20EN.txt",
    "CC-BY-4.0": "https://creativecommons.org/licenses/by/4.0/legalcode.txt",
    "CC-BY-SA-4.0": "https://creativecommons.org/licenses/by-sa/4.0/legalcode.txt",
    "OFL-1.1": "https://openfontlicense.org/open-font-license-official-text/",
}


def emit_license(root, spdx_in, holder=None, year=None, path=None, force=False, policy=None):
    """写 LICENSE。返回退出码：0 成功 / 3 参数或取不到文本。"""
    spdx = canon_id(spdx_in)
    if not spdx:
        print(f"认不出这个协议标识: {spdx_in!r}", file=sys.stderr)
        return 3
    year = str(year or time.strftime("%Y"))

    # 取全文：内置 → 系统官方文本 → 都没有就拒绝
    body = None
    src = ""
    if spdx in EMIT_BUILTIN:
        if not holder:
            print(f"{spdx} 的版权行需要 --holder（例：--holder \"张三\"）", file=sys.stderr)
            return 3
        body = EMIT_BUILTIN[spdx].format(year=year, holder=holder)
        src = "内置权威文本"
    elif spdx in EMIT_SYSTEM:
        for d in SYSLIC_DIRS:
            f = os.path.join(d, EMIT_SYSTEM[spdx])
            if os.path.isfile(f):
                with open(f, encoding="utf-8", errors="replace") as fh:
                    body = fh.read()
                src = f
                break
        if body is None:
            print(f"{spdx} 需要系统里的官方全文，但没找到（查过 {list(SYSLIC_DIRS)}）", file=sys.stderr)
            return 3
    else:
        url = EMIT_URLS.get(spdx)
        print(f"**不生成 {spdx}**：本机没有可信全文，而自己拼一份是危险的。", file=sys.stderr)
        if url:
            print(f"  官方全文：{url}", file=sys.stderr)
            print(f"  拿到后存为 {os.path.join(root, 'LICENSE')} 即可。", file=sys.stderr)
        return 3

    # 先判 "-"，再 abspath —— 反了的话 "-" 会被解析成 <cwd>/-，print-to-stdout 永远走不到（真 bug）。
    if path == "-":
        print(body, end="")
        return 0
    dest = os.path.abspath(path or os.path.join(root, "LICENSE"))
    if os.path.exists(dest) and not force:
        print(f"{dest} 已存在，未覆盖（确要覆盖加 --force）", file=sys.stderr)
        return 3
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        f.write(body)

    cls = ""
    try:
        cls = policy.info(spdx)[0] if policy else ""
    except Exception:
        cls = ""
    print(f"✅ 已写入 {dest}")
    print(f"   协议 = {spdx}" + (f"（{cls}）" if cls else "") + f"   全文来源 = {src}")
    if spdx in ("GPL-2.0-only", "GPL-3.0-only", "LGPL-2.1-only", "LGPL-3.0-only",
                "MPL-2.0", "Apache-2.0"):
        print("   ⚠️ 这是带义务的协议：源码文件头/README 里请写上 SPDX 标识"
              "（如 `SPDX-License-Identifier: GPL-3.0-only`），不要只扔个 LICENSE 文件。")
    if spdx == "Apache-2.0":
        print("   ⚠️ Apache-2.0 分发时要带 NOTICE（若原作品有）；改过的文件要标注已修改。")
    # 发布形态的落地提醒（GitHub / 插件市场各要一份元数据）
    print("   发布前还要办的两件事：")
    print("     · GitHub：仓库根放 LICENSE 即可被自动识别；README 里写一句协议名更醒目。")
    print("     · npm / 插件包：package.json 要 `\"license\": \"" + spdx + "\"`，"
          "且 `files` 里别漏掉 LICENSE（否则装下来的人看不到协议）。")
    print(f"   自检：python3 bin/license-audit.py {root} --mode distribute --strict")
    return 0


def _short(p, n=60):
    if not p:
        return ""
    p = str(p)
    return p if len(p) <= n else "…" + p[-n:]


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main(argv):
    ap = argparse.ArgumentParser(description="开源协议合规审计（零依赖）")
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--mode", choices=["internal", "service", "distribute"])
    ap.add_argument("--policy")
    ap.add_argument("--python-env", action="append", default=[])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--max-depth", type=int, default=6)
    ap.add_argument("--out")
    ap.add_argument("--emit-license", metavar="SPDX",
                    help="生成 LICENSE 文件（MIT/ISC/BSD/Apache-2.0/GPL/LGPL/MPL/CC0 等；"
                         "本机没有权威全文的协议会拒绝生成并给官方地址）")
    ap.add_argument("--holder", metavar="NAME", help="版权行里的名称（MIT/ISC/BSD 必填）")
    ap.add_argument("--year", metavar="YYYY", help="版权年份，默认当年")
    ap.add_argument("--license-path", metavar="PATH", help="LICENSE 落点，默认 <project>/LICENSE")
    ap.add_argument("--force", action="store_true", help="允许覆盖已存在的 LICENSE")
    ap.add_argument("--emit-third-party", metavar="PATH",
                    help="生成 THIRD-PARTY 归属声明草稿到 PATH（发布前必备，缺它算违规）")
    ap.add_argument("--audio", action="store_true",
                    help="扫音频/音乐素材（mp3/wav/flac/ogg/m4a/mid/midi/sf2 等），读标签与 sidecar 许可")
    ap.add_argument("--identify", action="store_true",
                    help="用 AcoustID + fpcalc 做指纹识别（隐含 --audio；需要 ACOUSTID_CLIENT_KEY）")
    ap.add_argument("--fpcalc", metavar="PATH",
                    default=os.environ.get("FPCALC", "fpcalc"),
                    help="fpcalc 可执行文件（默认 $FPCALC 或 PATH 里的 fpcalc）")
    a = ap.parse_args(argv)

    here = Path(__file__).resolve().parent.parent
    policy_path = a.policy or str(here / "policy.json")
    if not os.path.isfile(policy_path):
        print(f"找不到策略文件: {policy_path}", file=sys.stderr)
        return 3
    root = os.path.abspath(a.project)
    if not os.path.isdir(root):
        print(f"不是目录: {root}", file=sys.stderr)
        return 3

    policy = Policy(policy_path)
    if a.emit_license:
        return emit_license(root, a.emit_license, holder=a.holder, year=a.year,
                            path=a.license_path, force=a.force, policy=policy)
    cfg = {
        "max_depth": a.max_depth,
        "rules": policy.rules,
        "python_envs": a.python_env,
        "audio": policy.audio,
    }
    mode = a.mode or policy.p.get("default_mode", "distribute")

    logs = []
    log = logs.append
    log(f"扫描 {root}")
    log(f"分发形态 = {mode}")

    audio_enabled = bool(a.audio or a.identify)
    client_key = os.environ.get("ACOUSTID_CLIENT_KEY", "")
    user_key = os.environ.get("ACOUSTID_USER_KEY", "")
    if a.identify:
        if not client_key:
            print("--identify 需要环境变量 ACOUSTID_CLIENT_KEY（在 acoustid.org 注册应用后获得；"
                  "不要写进仓库/命令历史）", file=sys.stderr)
            return 3
        if not shutil.which(a.fpcalc):
            print(f"找不到 fpcalc：{a.fpcalc}（Chromaprint 的命令行工具；可用 --fpcalc 或 $FPCALC 指定）",
                  file=sys.stderr)
            return 3
        if not user_key:
            print("提示：AcoustID 自 2027-01-01 起查询需要用户 API key；请设置 ACOUSTID_USER_KEY。",
                  file=sys.stderr)

    # 自身协议
    project_lic = {"spdx": None, "conf": None, "file": None}
    for n in ("LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "COPYING", "COPYING.md"):
        fp = os.path.join(root, n)
        if os.path.isfile(fp):
            spdx, conf = sniff_file(fp)
            project_lic = {"spdx": spdx, "conf": conf, "file": n}
            break
    if not project_lic["spdx"]:
        spdx, conf, f = sniff_dir(root)
        if spdx:
            project_lic = {"spdx": spdx, "conf": conf, "file": f}

    deps = []
    deps += collect_node(root, cfg, log)
    deps += collect_python(root, cfg, log)
    advisories = []
    manifests = collect_manifests(root, cfg, log)
    if "Rust" in manifests:
        advisories.append("Rust 依赖（Cargo.lock 存在）：本工具不解析 crates 逐包协议，请另跑 `cargo deny check licenses`。")
    if "Go" in manifests:
        advisories.append("Go 依赖（go.mod/go.sum）：请另跑 `go-licenses check ./...`。")
    if "Java/Maven" in manifests:
        advisories.append("Java 依赖（pom.xml）：请另跑 `mvn license:add-third-party` 或 ORT。")
    deps += find_vendored_binaries(root, cfg, log)

    # 去重
    seen, uniq = set(), []
    for d in deps:
        if d.key() in seen:
            continue
        seen.add(d.key())
        uniq.append(d)
    deps = uniq

    # 判定（真实组件）
    verdicts = {}
    for d in deps:
        if d.kind == "workspace":
            # monorepo 内部包：协议跟随项目自身，单列没有意义
            verdicts[d.key()] = {
                "verdict": OK,
                "note": f"monorepo 内部包，继承项目协议 {project_lic['spdx'] or '（未知）'}",
                "branches": [], "chosen": {"ids": []},
            }
            continue
        verdicts[d.key()] = evaluate(d, policy, mode, project_lic["spdx"], cfg)

    # 项目级检查：不是"某个依赖"的问题，而是仓库本身的合规缺口，同样一票否决。
    # 以前我把这类问题嫁接到某个组件的判定上 —— 那是错的：会让报告把"缺归属清单"
    # 说成"tool.exe 协议不明"，误导排查方向。
    attribution = find_attribution(root, cfg)
    vendored = [d for d in deps if d.kind == "vendored"]
    project_issues = []
    if (vendored and mode == "distribute"
            and cfg["rules"].get("vendored_binary_requires_attribution") and not attribution):
        project_issues.append(Dep(
            "(缺少第三方归属清单)", "", "—", f"{len(vendored)} 个随包二进制", "issue", "",
            f"随包分发了 {len(vendored)} 个第三方二进制，但仓库里没有 THIRD-PARTY/NOTICE 归属清单；"
            f"LGPL / Apache-2.0 等协议在分发时要求附许可全文与归属声明"))
    if not project_lic["spdx"] and mode == "distribute" and cfg["rules"].get("missing_project_license"):
        project_issues.append(Dep(
            "(项目无 LICENSE)", "", "—", "仓库根目录", "issue", "",
            "没有 LICENSE 文件：默认全保留版权，既不能合规开源发布，别人也无法合法使用"))
    for d in project_issues:
        deps.append(d)
        verdicts[d.key()] = {
            "verdict": VIOLATION, "note": d.note, "branches": [],
            "chosen": {"ids": [{"license": "—", "class": "项目缺口",
                                "action": VIOLATION, "note": d.note}]},
        }

    if a.emit_third_party:
        doc = emit_third_party(root, mode, project_lic, deps, verdicts, policy)
        with open(a.emit_third_party, "w", encoding="utf-8") as f:
            f.write(doc)
        print(f"已生成归属声明草稿：{a.emit_third_party}", file=sys.stderr)

    audio = []
    audio_verdicts = {}
    audio_buckets = OrderedDict((k, []) for k in (VIOLATION, UNKNOWN, ATTENTION, OK))
    if audio_enabled:
        audio = collect_audio(root, cfg, log, policy, identify=a.identify,
                              fpcalc=a.fpcalc, client_key=client_key, user_key=user_key)
        for asset in audio:
            v = evaluate_audio(asset, policy, mode, cfg)
            audio_verdicts[asset.key()] = v
            audio_buckets[v["verdict"]].append(asset)
        if audio:
            advisories.append("音频/音乐素材：AcoustID 指纹识别只回答『像哪首歌』，不回答『有没有授权』；"
                              "识别≠授权，同步许可（词曲+录音）、采样、Content ID 仍需人工/法务。")
            advisories.append("AcoustID 条款：服务对非商业用途免费；商业应用需通过 acoustid.biz 另行登记；"
                              "自 2027-01-01 起查询还需要用户 API key（ACOUSTID_USER_KEY）。")
        elif a.audio:
            advisories.append("未找到音频/音乐素材（--audio）；这不等于项目里没有，检查扩展名与目录。")

    report, buckets, overall = build_report(root, policy, mode, project_lic, deps,
                                            verdicts, advisories, attribution, cfg, None,
                                            audio=[(x, audio_verdicts[x.key()]) for x in audio])

    res = {
        "project": root,
        "mode": mode,
        "tool_version": TOOL_VERSION,
        "policy_version": policy.p.get("version"),
        "project_license": project_lic,
        "attribution_file": attribution,
        "summary": {k: len(v) for k, v in buckets.items()},
        "overall": overall,
        "violations": [dict(d.to_json(), verdict=verdicts[d.key()]["verdict"],
                            reason=verdicts[d.key()]["note"]) for d in buckets[VIOLATION]],
        "unknown": [d.to_json() for d in buckets[UNKNOWN]],
        "attention": [dict(d.to_json(), need=verdicts[d.key()]["note"]) for d in buckets[ATTENTION]],
        "advisories": advisories,
        "logs": logs,
        "audio": {
            "enabled": audio_enabled,
            "summary": {k: len(v) for k, v in audio_buckets.items()},
            "assets": [dict(x.to_json(), verdict=audio_verdicts[x.key()]["verdict"],
                            notes=audio_verdicts[x.key()].get("audio_notes", []))
                       for x in audio],
        },
    }

    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        outdir = a.out or str(here / "out")
        name = os.path.basename(root.rstrip(os.sep)) or "project"
        fn = f"{name}-{time.strftime('%Y%m%d-%H%M')}.md"
        # 默认目录是 web 工作区里的 out/；在别的渠道（QQ/飞书）跑时那里不可写
        # （各渠道沙箱只放行自己的 cwd）。写不进去就退到临时目录，不要因此让整次审计白跑。
        rp = None
        for cand in (outdir, tempfile.mkdtemp(prefix="license-audit-")):
            try:
                os.makedirs(cand, exist_ok=True)
                cand_path = os.path.join(cand, fn)
                with open(cand_path, "w", encoding="utf-8") as f:
                    f.write(report)
                rp = cand_path
                if cand != outdir:
                    print(f"  （默认输出目录 {outdir} 不可写，报告已改写到 {cand}；可用 --out 指定）")
                break
            except OSError:
                continue
        if rp is None:
            print("  报告无法落盘（可用 --out 指定目录，或加 --json 直接输出）\n")
            print(report)
        # 终端摘要
        print(f"\n=== 协议合规审计 · {name} · 形态={mode} ===")
        for line in logs:
            print("  " + line if not line.startswith("  ") else line)
        print(f"\n  自身协议 ：{project_lic['spdx'] or '无 LICENSE'}（{project_lic.get('file') or '-'}）")
        print(f"  归属清单 ：{attribution or '缺失'}")
        print(f"  组件总数 ：{len(deps)}")
        if audio_enabled:
            print(f"  音频素材 ：{len(audio)}")
        if not deps and not audio:
            print("  ⚠️ 可审组件为 0 —— 这是「没有可判的对象」，**不等于合规**：")
            print("     本次只覆盖「项目自身协议」与「随包二进制」，第三方依赖一项都没审到。")
            print("     若目录里本应有依赖，先确认根目录是否指对、依赖清单是否缺失。")
        print(f"  ⛔ 违规 {len(buckets[VIOLATION])} / ❓ 无法判定 {len(buckets[UNKNOWN])} / "
              f"⚠️ 需补义务 {len(buckets[ATTENTION])} / ✅ 通过 {len(buckets[OK])}")
        if audio_enabled:
            print(f"  🎵 音频素材：⛔ {len(audio_buckets[VIOLATION])} / ❓ {len(audio_buckets[UNKNOWN])} / "
                  f"⚠️ {len(audio_buckets[ATTENTION])} / ✅ {len(audio_buckets[OK])}")
        if buckets[VIOLATION]:
            print("\n  ⛔ 违规：")
            for d in buckets[VIOLATION][:20]:
                print(f"     - {d.name} {d.version} [{d.expr}]  {verdicts[d.key()]['note']}")
        if buckets[UNKNOWN]:
            print("\n  ❓ 无法判定：")
            for d in buckets[UNKNOWN][:20]:
                print(f"     - {d.name} {d.version} [{d.expr}] ({d.source})")
        if buckets[ATTENTION] and a.verbose:
            print("\n  ⚠️ 需补义务：")
            for d in buckets[ATTENTION][:40]:
                print(f"     - {d.name} [{d.expr}]  {verdicts[d.key()]['note']}")
        elif buckets[ATTENTION]:
            from collections import Counter
            c = Counter(d.expr.split("  #")[0] for d in buckets[ATTENTION])
            print("\n  ⚠️ 需补义务（协议分布）：" + "，".join(f"{k}×{v}" for k, v in c.most_common(8)))
        if audio_buckets[VIOLATION]:
            print("\n  ⛔ 音频违规：")
            for asset in audio_buckets[VIOLATION][:20]:
                print(f"     - {asset.relpath} [{asset.license_id or '未声明'}]")
        if audio_buckets[UNKNOWN]:
            print("\n  ❓ 音频无法判定：")
            for asset in audio_buckets[UNKNOWN][:20]:
                print(f"     - {asset.relpath} [{(asset.license_id or asset.license_raw or '未声明')}] "
                      f"({asset.license_source or '无许可标签'})")
        print(f"\n  报告已写入：{rp}")
        print(f"  总体结论：{SEV_ICON[overall]} {overall}"
              + ("（无可审组件，不等于合规）" if not deps and not audio else ""))

    if buckets[VIOLATION] or audio_buckets[VIOLATION]:
        return 1
    if a.strict and (buckets[UNKNOWN] or audio_buckets[UNKNOWN]):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))