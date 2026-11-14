#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
selftest.py —— license-audit 的回归自测（零依赖，`python3 bin/selftest.py` 直接跑）

存在理由：开发过程中反复踩同一类坑，且其中两次是 str.replace 静默失配、
改一处不影响另一处 —— 没有断言就发现不了。每个 case 都对应一个真踩过的 bug。

覆盖：
  A. 协议字符串归一化（括号剥离不能吃字、or-later 后缀、简写）
  B. SPDX 表达式识别（整句人话不能被切成假协议）
  C. DNF 展开（AND/OR 语义）
  D. 判定矩阵（四种分发形态 × 常见协议）
  E. LICENSE 文本识别（含"聚合文件"误判陷阱）
  F. 端到端（造一个带 GPL 依赖的项目，验退出码与降级）
  G. 出证（--emit-license 只搬权威全文，拒绝自己拼；覆盖需 --force）
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "bin"))

spec = importlib.util.spec_from_file_location("license_audit", HERE / "bin" / "license-audit.py")
la = importlib.util.module_from_spec(spec)
spec.loader.exec_module(la)

POLICY = la.Policy(str(HERE / "policy.json"))

fails = []
checks = [0]


def eq(got, want, label):
    checks[0] += 1
    if got != want:
        fails.append(f"{label}\n     期望: {want!r}\n     实得: {got!r}")


def ok(cond, label):
    checks[0] += 1
    if not cond:
        fails.append(f"{label}（断言为假）")


# ---------------------------------------------------------------- A. 归一化
print("A. 协议字符串归一化")
eq(la.canon_id("MIT"), "MIT", "A1 MIT 原样")
eq(la.canon_id("GPLv3"), "GPL-3.0", "A2 GPLv3 → GPL-3.0")
eq(la.canon_id("LGPL-3.0-or-later"), "LGPL-3.0", "A3 -or-later 后缀归一")
eq(la.canon_id("GPL-2.0-only"), "GPL-2.0", "A4 -only 后缀归一")
eq(la.canon_id("ISC License (ISCL)"), "ISC", "A5 尾部括号不能被吃掉（真 bug：曾剥成 'ISC License (ISCL'）")
eq(la.canon_id("Apache"), "Apache-2.0", "A6 PyPI 简写 Apache")
eq(la.canon_id("New BSD License"), "BSD-3-Clause", "A7 简写 New BSD")
eq(la.canon_id("(MIT)"), "MIT", "A8 整体包裹的括号应剥掉")
eq(la.expr_core("MIT  # 从 LICENSE 识别"), "MIT", "A9 剥掉我们追加的注释尾巴")

# ------------------------------------------------- B. 是不是 SPDX 表达式
print("B. SPDX 表达式识别")
ok(la.is_spdx_expression("MIT"), "B1 单个 id")
ok(la.is_spdx_expression("(MIT OR GPL-3.0)"), "B2 带括号的表达式")
ok(la.is_spdx_expression("MIT OR Apache-2.0"), "B3 常规 OR")
ok(la.is_spdx_expression("MIT or Apache-2.0"), "B4 小写 or 但两端是合法 id，仍算表达式")
ok(la.is_spdx_expression("MPL-2.0 AND MIT"), "B5 AND")
ok(la.is_spdx_expression("Apache-2.0 WITH LLVM-exception"), "B6 WITH")
ok(not la.is_spdx_expression(
    "Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License"),
   "B7 整句人话不能被当成表达式（真 bug：曾被切成叫 'Dual' 的假协议）")
ok(not la.is_spdx_expression("Standard 'no charge' license: https://gsap.com/x."),
   "B8 GSAP 那种整句许可")
ok(not la.is_spdx_expression("BSD-3-Clause, Apache-2.0, dependency licenses"),
   "B9 逗号罗列 + 含糊措辞不算标准表达式")

# ---------------------------------------------------------------- C. DNF
print("C. AND/OR 展开")
d = la.to_dnf("(MIT OR GPL-3.0)")
eq(len(d), 2, "C1 OR 展开成 2 个分支")
d = la.to_dnf("MIT AND Apache-2.0")
eq(len(d), 1, "C2 AND 不增分支")
eq(sorted(i for i, _ in d[0]), ["Apache-2.0", "MIT"], "C3 AND 分支里两件都在")
d = la.to_dnf("(MIT OR GPL-3.0) AND Apache-2.0")
eq(len(d), 2, "C4 混合表达式展开")
ok(all(len(br) == 2 for br in d), "C5 每个分支都含 Apache-2.0")

# --------------------------------------------------------- D. 判定矩阵
print("D. 判定矩阵")


def verdict(expr, mode="distribute", project=None):
    dep = la.Dep("t", "1.0", expr, "test", "npm")
    return la.evaluate(dep, POLICY, mode, project, {})["verdict"]


eq(verdict("MIT"), "OK", "D1 MIT 分发 OK")
eq(verdict("Apache-2.0"), "OK", "D2 Apache-2.0 分发 OK")
eq(verdict("MPL-2.0"), "ATTENTION", "D3 MPL 分发要补义务")
eq(verdict("GPL-3.0"), "VIOLATION", "D4 GPL 分发违规")
eq(verdict("GPL-3.0", "internal"), "OK", "D5 GPL 纯内部使用放行")
eq(verdict("AGPL-3.0", "internal"), "OK", "D6 AGPL 纯内部使用放行")
eq(verdict("AGPL-3.0", "service"), "VIOLATION", "D7 AGPL 做 SaaS 违规")
eq(verdict("GPL-3.0", "service"), "ATTENTION", "D8 GPL 做 SaaS 只是注意")
eq(verdict("MIT OR GPL-3.0"), "OK", "D9 OR 可择优（双许可选 MIT）")
eq(verdict("MIT AND GPL-3.0"), "VIOLATION", "D10 AND 必须全部满足，取最坏")
eq(verdict("Apache-2.0 WITH LLVM-exception"), "OK", "D11 已知例外条款可放行")
eq(verdict("UNLICENSED"), "UNKNOWN", "D12 UNLICENSED 不能当合规")
eq(verdict("SEE LICENSE IN LICENSE"), "UNKNOWN", "D13 语句式占位必须是 UNKNOWN")
eq(verdict("GPL-3.0", "distribute", project="GPL-3.0"), "OK",
   "D14 项目自身就是 GPL-3.0 时，GPL-3.0 依赖合法")
eq(verdict("AGPL-3.0", "distribute", project="GPL-3.0"), "VIOLATION",
   "D15 同族规则不能把 AGPL 也放过")
eq(verdict("GSAP-Std", "distribute"), "UNKNOWN", "D16 未知字符串不得蒙对")
eq(verdict("Standard 'no charge' license: https://gsap.com/x."), "ATTENTION",
   "D17 厂商自定义许可按 custom 处理")

# --- CC 内容类（2026-11-07 补：ND / NC-SA / NC-ND 三种组合）---
eq(verdict("CC-BY-ND-4.0"), "ATTENTION", "D18 CC BY-ND 可原样分发，但要署名且不得修改")
eq(verdict("CC-BY-NC-SA-4.0"), "VIOLATION", "D19 CC BY-NC-SA 禁商用 ⇒ 分发即违规")
eq(verdict("CC-BY-NC-ND-4.0"), "VIOLATION", "D20 CC BY-NC-ND 最严一档，分发即违规")
eq(verdict("CC-BY-4.0"), "OK", "D21 纯 BY 仍按 permissive，别把它一并收严")
eq(la.canon_id("CC BY-NC-SA 4.0"), "CC-BY-NC-SA-4.0", "D22 空格分隔的 CC 写法要能归一化")
eq(la.canon_id("cc-by-nd"), "CC-BY-ND-4.0", "D23 无版本号的 CC 写法落到 4.0")
eq(la.canon_id("CC BY NC SA 4.0"), "CC-BY-NC-SA-4.0", "D24 全空格写法也要归一化")
eq(la.sniff_text("Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International")[0],
   "CC-BY-NC-SA-4.0", "D25 CC 文本指纹：NC+SA 不能退化成纯 NC")
eq(la.sniff_text("Creative Commons Attribution-NoDerivatives 4.0 International")[0],
   "CC-BY-ND-4.0", "D26 CC 文本指纹：ND")

# ------------------------------------------- E. LICENSE 文本识别
print("E. LICENSE 文本识别")


def sniff(txt):
    return la.sniff_text(txt)[0]


eq(sniff("MIT License\nPermission is hereby granted, free of charge, to any person "
         "obtaining a copy of this software and associated documentation files... "
         "to deal in the Software without restriction"), "MIT", "E1 MIT 正文")
eq(sniff("Apache License\nVersion 2.0, January 2004\nhttp://www.apache.org/licenses/"),
   "Apache-2.0", "E2 Apache-2.0 正文")
eq(sniff("GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007"), "GPL-3.0", "E3 GPL-3.0 正文")
eq(sniff("GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3, 19 November 2007"), "AGPL-3.0",
   "E4 AGPL 正文")
eq(sniff('License for use and distribution\n- The "GNU LGPL" as main license for most '
         'of the code\n- The "GNU LGPL" with "unRAR license restriction" for some code'),
   "LGPL-2.1-with-unRAR", "E5 7-Zip 的 LGPL+unRAR 短写法（真 bug：曾被当成纯 LGPL）")
eq(sniff("Mozilla Public License Version 2.0\n1. Definitions"), "MPL-2.0", "E6 MPL 正文")
eq(sniff("木兰宽松许可证，第2版\n..."), "MulanPSL-2.0", "E7 木兰协议")
eq(sniff("某公司内部文件，未经许可不得复制"), None, "E8 认不出的文本必须返回 None 而不是瞎猜")

# 聚合文件陷阱：scipy/pandas 的 LICENSE 里塞了一堆第三方许可，
# 全文关键词匹配会把它们判成 AGPL/GPL（真实误报）。
scipy_like = (
    "Copyright (c) 2001-2002 Enthought, Inc.  All rights reserved.\n\n"
    "Redistribution and use in source and binary forms, with or without modification,\n"
    "are permitted provided that the following conditions are met:\n\n"
    "  a. Redistributions of source code must retain the above copyright notice\n"
    "  b. Redistributions in binary form must reproduce the above copyright notice\n"
    "  c. Neither the name of the copyright holder nor the names of its contributors\n\n"
    "--- third party licenses ---\n"
    "GNU AFFERO GENERAL PUBLIC LICENSE Version 3, 19 November 2007\n"
)
eq(sniff(scipy_like[:la.SNIFF_HEAD]), "BSD-3-Clause", "E9 只嗅文件头，聚合段落不得误判")
tmpd = tempfile.mkdtemp(prefix="la-selftest-")
try:
    os.makedirs(os.path.join(tmpd, "pkg"))
    open(os.path.join(tmpd, "pkg", "LICENSE-3RD-PARTY.txt"), "w").write(
        "GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3")
    open(os.path.join(tmpd, "pkg", "LICENSE"), "w").write("Apache License\nVersion 2.0")
    eq(la.sniff_dir(os.path.join(tmpd, "pkg"))[0], "Apache-2.0",
       "E10 目录里同时有 LICENSE 和 *-3RD-PARTY* 时，必须取 LICENSE")

    # ------------------------------------------------------------ F. 端到端
    print("F. 端到端")
    proj = os.path.join(tmpd, "demo")
    os.makedirs(os.path.join(proj, "node_modules", "good"))
    os.makedirs(os.path.join(proj, "node_modules", "bad"))
    json.dump({"name": "demo", "version": "1.0.0", "license": "MIT"},
              open(os.path.join(proj, "package.json"), "w"))
    open(os.path.join(proj, "LICENSE"), "w").write("MIT License")
    json.dump({"name": "good", "version": "1.0.0", "license": "MIT"},
              open(os.path.join(proj, "node_modules", "good", "package.json"), "w"))
    json.dump({"name": "bad", "version": "1.0.0", "license": "AGPL-3.0"},
              open(os.path.join(proj, "node_modules", "bad", "package.json"), "w"))

    def quiet(args):
        """端到端只关心退出码，把 JSON 输出吞掉，别把自测结果淹了"""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            return la.main(args)

    rc = quiet([proj, "--mode", "internal", "--json"])
    eq(rc, 0, "F1 内部使用：含 AGPL 依赖也应通过（退出码 0）")
    rc = quiet([proj, "--mode", "distribute", "--json"])
    eq(rc, 1, "F2 对外分发：含 AGPL 依赖必须失败（退出码 1）")
    rc = quiet([proj, "--mode", "service", "--json"])
    eq(rc, 1, "F3 做 SaaS：AGPL 依赖必须失败")

    # ------------------------------------------------- G. 出证（--emit-license）
    print("G. 出证")
    pub = os.path.join(tmpd, "pub")
    os.makedirs(pub)
    rc = quiet([pub, "--emit-license", "MIT", "--holder", "测试作者", "--year", "2026"])
    eq(rc, 0, "G1 能生成 MIT")
    mit = open(os.path.join(pub, "LICENSE"), encoding="utf-8").read()
    ok("测试作者" in mit and "2026" in mit, "G2 版权行填对了（作者+年份）")
    eq(la.sniff_text(mit)[0], "MIT", "G3 生成的文本能被自己的嗅探器认回 MIT（闭环）")
    eq(la.sniff_dir(pub)[0], "MIT", "G4 生成后审计能认出项目自身协议")

    rc = quiet([pub, "--emit-license", "MIT", "--holder", "别人"])
    eq(rc, 3, "G5 已存在 LICENSE 时默认拒绝覆盖（退出码 3）")
    ok(open(os.path.join(pub, "LICENSE"), encoding="utf-8").read() == mit,
       "G6 拒绝覆盖时原文件一个字节都没动")
    rc = quiet([pub, "--emit-license", "MIT", "--holder", "别人", "--force"])
    eq(rc, 0, "G7 --force 才允许覆盖")
    ok("别人" in open(os.path.join(pub, "LICENSE"), encoding="utf-8").read(),
       "G8 覆盖后确实换成了新作者")

    # 长文本不许自己拼：必须与系统官方全文逐字节一致
    syssrc = "/usr/share/common-licenses/Apache-2.0"
    if os.path.isfile(syssrc):
        ap = os.path.join(tmpd, "apache")
        os.makedirs(ap)
        rc = quiet([ap, "--emit-license", "Apache-2.0"])
        eq(rc, 0, "G9 能生成 Apache-2.0")
        ok(open(os.path.join(ap, "LICENSE"), "rb").read() == open(syssrc, "rb").read(),
           "G10 Apache-2.0 与 /usr/share/common-licenses 官方文本逐字节一致（不是自己编的）")

    # 本机没有权威全文的协议：必须拒绝，且不落半分文件
    agpl = os.path.join(tmpd, "agpl")
    os.makedirs(agpl)
    rc = quiet([agpl, "--emit-license", "AGPL-3.0"])
    eq(rc, 3, "G11 本机无 AGPL 全文时必须拒绝生成（退出码 3）")
    ok(not os.path.exists(os.path.join(agpl, "LICENSE")),
       "G12 拒绝时不留下半成品 LICENSE（宁可没有，也不要一份错的）")
    rc = quiet([agpl, "--emit-license", "这不是协议"])
    eq(rc, 3, "G13 认不出的标识必须拒绝")
    rc = quiet([agpl, "--emit-license", "MIT"])
    eq(rc, 3, "G14 MIT 缺 --holder 时必须拒绝（版权行不能留空）")
    # 预览模式：--license-path - 只打印、不落盘（曾因先 abspath 而永远走不到）
    pv = os.path.join(tmpd, "preview")
    os.makedirs(pv)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = la.main([pv, "--emit-license", "MIT", "--holder", "甲 (@jia)",
                      "--license-path", "-"])
    eq(rc, 0, "G15 --license-path - 预览模式可用")
    ok("甲 (@jia)" in buf.getvalue(), "G16 预览输出里版权行填对了")
    ok(not os.listdir(pv), "G17 预览模式不许落任何文件")
finally:
    shutil.rmtree(tmpd, ignore_errors=True)

# ---------------------------------------------------------------- 输出
print()
if fails:
    print(f"❌ {len(fails)} / {checks[0]} 项失败：\n")
    for f in fails:
        print("  ✗ " + f)
    sys.exit(1)
print(f"✅ 全部通过：{checks[0]} 项断言")