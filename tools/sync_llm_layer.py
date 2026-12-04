"""
sync_llm_layer.py - copy the LLM layer from a DOE Interviewer checkout

DOE Analyzer uses the same provider connectors and the same provider-neutral
call layer as DOE Interviewer. All JMP add-ins share ONE Python session, so the
Analyzer's copies carry their own prefix (doea_ instead of doei_).

    python tools/sync_llm_layer.py ../DOE-Interviewer           # write the copies
    python tools/sync_llm_layer.py ../DOE-Interviewer --check   # only compare

The Interviewer commit the copies came from is recorded in
tools/llm_layer_source.txt. CI cannot see the private Interviewer repo, so the
check runs locally (before and after carrying a fix over).
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (path in DOE Interviewer, path in DOE Analyzer)
FILES = [
    ("src/py/doei_llm.py", "src/py/doea_llm.py"),
    ("src/connectors/doei_common.py", "src/connectors/doea_common.py"),
    ("src/connectors/doei_openai.py", "src/connectors/doea_openai.py"),
    ("src/connectors/doei_anthropic.py", "src/connectors/doea_anthropic.py"),
    ("src/connectors/doei_gemini.py", "src/connectors/doea_gemini.py"),
    ("src/connectors/doei_local.py", "src/connectors/doea_local.py"),
    ("src/pythonPackageCheck_1.0.jsl", "src/pythonPackageCheck_1.0.jsl"),
]

REPLACE = [
    ("doei_", "doea_"),
    ("DOEI_", "DOEA_"),
    ("DOE Interviewer", "DOE Analyzer"),
]


def transform(text):
    for a, b in REPLACE:
        text = text.replace(a, b)
    return text


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    src_root = os.path.abspath(argv[1])
    check = "--check" in argv
    diffs = 0
    for src_rel, dst_rel in FILES:
        with open(os.path.join(src_root, src_rel), encoding="utf-8") as f:
            raw = f.read()
        # JMP's package checker template stays byte-for-byte unchanged
        want = raw if src_rel.endswith("pythonPackageCheck_1.0.jsl") else transform(raw)
        dst = os.path.join(ROOT, dst_rel)
        have = open(dst, encoding="utf-8").read() if os.path.exists(dst) else None
        if have == want:
            continue
        diffs += 1
        if check:
            print("DIFFERS:", dst_rel)
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                f.write(want)
            print("updated:", dst_rel)
    if not check:
        try:
            sha = subprocess.run(["git", "-C", src_root, "rev-parse", "HEAD"], capture_output=True,
                                 text=True, check=True).stdout.strip()
        except Exception:
            sha = "unknown"
        with open(os.path.join(ROOT, "tools", "llm_layer_source.txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write("DOE Interviewer commit: %s\n" % sha)
    print("%d file(s) %s" % (diffs, "differ" if check else "written"))
    return 1 if (check and diffs) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
