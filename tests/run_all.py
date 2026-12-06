"""Run every check: python tests/run_all.py  (builds dist/ first)."""
import glob, os, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# build first, then every tests/test_*.py, then the JSL linter (it also checks the built standalone script)
steps = [["build/build.py"]]
steps += [[os.path.relpath(p, ROOT).replace(os.sep, "/")] for p in sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py")))]
steps += [["tests/lint_jsl.py"]]
failed = []
for s in steps:
    print("\n=== %s ===" % s[0], flush=True)
    r = subprocess.run([sys.executable, os.path.join(ROOT, s[0])], cwd=ROOT)
    if r.returncode != 0:
        failed.append(s[0])
print("\nFAILED: " + ", ".join(failed) if failed else "\nAll checks passed.")
sys.exit(1 if failed else 0)
