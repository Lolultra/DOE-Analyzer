"""Static checks for JSL (JMP cannot run in CI):
- raw strings follow JMP's rule (the first ]\\ ends the string and must be followed by a quote)
- strings, comments, brackets balance; no ',,' / '(,' / ',)'
- every doea_NS:function(...) that is called is defined
- every doea_core./doea_llm. function called from JSL exists, and its doea_* arguments are sent
- embedded files in dist/DOE_Analyzer_standalone.jsl reconstruct exactly (when built)
"""
import glob, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, os.path.join(SRC, "py"))
ok = True


def strip_raw(src, f):
    global ok
    parts, pos = [], 0
    while True:
        a = src.find('"\\[', pos)
        if a < 0:
            parts.append(src[pos:]); break
        b = src.find(']\\', a + 3)
        if b < 0 or src[b + 2:b + 3] != '"':
            print("RAW STRING ENDS WITHOUT QUOTE", f, "line", src[:max(b, a)].count("\n") + 1); ok = False
            parts.append(src[pos:]); break
        parts.append(src[pos:a] + '""' + "\n" * src[a:b].count("\n"))
        pos = b + 3
    return "".join(parts)


def check(f, defs, refs):
    global ok
    src = open(f, encoding="utf-8").read()
    s = strip_raw(src, f)
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if s.startswith("//", i):
            j = s.find("\n", i); j = n if j < 0 else j
            if "/*" in s[i:j] or "*/" in s[i:j]:
                print("'/*' OR '*/' INSIDE A // COMMENT", f, "line", s[:i].count("\n") + 1); ok = False
            i = j; continue
        if s.startswith("/*", i):
            j = s.find("*/", i)
            if j < 0: print("UNCLOSED COMMENT", f); ok = False; break
            if "/*" in s[i + 2:j]:
                # JSL block comments nest: an inner /* swallows the closing */ and the rest of the file
                print("NESTED '/*' INSIDE A BLOCK COMMENT", f, "line", s[:i + 2 + s[i + 2:j].find("/*")].count("\n") + 1); ok = False
            out.append("\n" * s[i:j].count("\n")); i = j + 2; continue
        if c == '"':
            j = i + 1
            while j < n and s[j] != '"':
                if s.startswith("\\!", j): j += 3; continue
                if s[j] == "\n": print("NEWLINE IN STRING", f, s[:i].count("\n") + 1); ok = False
                j += 1
            if j >= n: print("UNCLOSED STRING", f, s[:i].count("\n") + 1); ok = False; break
            out.append('""'); i = j + 1; continue
        out.append(c); i += 1
    code = "".join(out)
    stack, pairs = [], {")": "(", "]": "[", "}": "{"}
    for k, ch in enumerate(code):
        if ch in "([{": stack.append(ch)
        elif ch in ")]}":
            if not stack or stack[-1] != pairs[ch]:
                print("BRACKET MISMATCH", f, "line", code[:k].count("\n") + 1); ok = False; break
            stack.pop()
    if stack: print("UNCLOSED BRACKETS", f, stack[-3:]); ok = False
    for m in re.finditer(r",\s*,|\(\s*,|,\s*\)", code):
        print("COMMA ODDITY", f, code[:m.start()].count("\n") + 1, repr(m.group())); ok = False
    # JSL list literals do NOT evaluate their elements: {doea_NS:x} holds the name, not its value
    for m in re.finditer(r"\{[^{}]*doea_NS:[^{}]*\}", code):
        before = code[max(0, m.start() - 12):m.start()]
        if "Eval List(" not in before:
            print("UNEVALUATED VARIABLE IN LIST LITERAL (use Eval List)", f, "line",
                  code[:m.start()].count("\n") + 1, m.group(0)[:60]); ok = False
    for m in re.finditer(r"doea_NS:(\w+)\s*=", code): defs.add(m.group(1))
    for m in re.finditer(r"doea_NS:(\w+)\s*\(", code): refs.setdefault(m.group(1), f)
    return src


defs, refs = set(), {}
THIRD_PARTY = ("pythonPackageCheck_1.0.jsl",)   # JMP's template, used unchanged
files = sorted(f for f in glob.glob(os.path.join(SRC, "**", "*.jsl"), recursive=True)
               if os.path.basename(f) not in THIRD_PARTY)
files += sorted(glob.glob(os.path.join(ROOT, "tools", "*.jsl")))   # probe script: same syntax checks
alljsl = "".join(check(f, defs, refs) for f in files)
missing = sorted(k for k in refs if k not in defs)
if missing: print("UNDEFINED doea_NS functions:", missing); ok = False

import importlib
PY_MODULES = sorted(os.path.splitext(f)[0] for f in os.listdir(os.path.join(SRC, "py"))
                    if f.startswith("doea_") and f.endswith(".py"))
mods = {m: importlib.import_module(m) for m in PY_MODULES}
for mod, name in re.findall(r"\b(doea_[a-z]+)\.(\w+)\(", alljsl):
    if mod in mods and not hasattr(mods[mod], name):
        print("MISSING PYTHON FUNCTION", mod + "." + name); ok = False
sent = set(re.findall(r"Python Send\(\s*(\w+)\s*\)", alljsl))
for call in re.findall(r'doea_NS:py\(\s*"([^"]+)"', alljsl):
    for v in re.findall(r"\b(doea_\w+)\b", call):
        if v not in mods and v not in sent:
            print("PYTHON ARG NOT SENT", v, "in", call); ok = False

standalone = os.path.join(ROOT, "dist", "DOE_Analyzer_standalone.jsl")
if os.path.exists(standalone):
    check(standalone, set(), {})
    s = open(standalone, encoding="utf-8").read()
    n = 0
    for m in re.finditer(r'doea_files\["([^"]+)"\] = ', s):
        rel, pos, buf = m.group(1), m.end(), ""
        while True:
            e = s.find(']\\', pos + 3)
            buf += s[pos + 3:e]
            pos = e + 3
            if s.startswith(" || ", pos): pos += 4; continue
            break
        if buf != open(os.path.join(SRC, rel), encoding="utf-8").read():
            print("EMBEDDED FILE DIFFERS", rel); ok = False
        n += 1
    print("standalone: %d embedded files checked" % n)

print("JSL files:", len(files), "| functions defined:", len(defs))
print("ALL OK" if ok else "PROBLEMS FOUND")
sys.exit(0 if ok else 1)
