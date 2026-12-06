# DOE Analyzer

A JMP 19 add-in that guides you through the analysis of a designed experiment,
like an experienced statistician sitting next to you. JMP computes every
statistic; the add-in checks the results with fixed rules and decides the next
step; a large language model explains the results in the language of your
process. Sibling of [DOE Interviewer](https://github.com/Lolultra/DOE-Interviewer)
(planning a DOE).

> Internal project. The JMP-provided model is reached through the
> LLM Report Chat endpoint for demos only - get approval before distributing.

Design review: [DOE Analyzer - design review](https://claude.ai/artifact/JEYXpTusoARsaHzYY1jynx)

## Download

Every push builds both files. Open the latest run under **Actions**, then
download the artifact. Tagged versions (`v0.1.0`, ...) appear under
**Releases**.

| File | Use |
| --- | --- |
| `DOEAnalyzer.jmpaddin` | Double-click in JMP 19 to install; start from Add-Ins > DOE Analyzer |
| `DOE_Analyzer_standalone.jsl` | Open in JMP and run (Ctrl+R) without installing; best for troubleshooting |

User documentation: [`src/README.md`](src/README.md). It also opens from the
add-in's Help button. What to click and what to expect in JMP: [`TESTING.md`](TESTING.md).

## Probe script

`tools/probe_jmp.jsl` tries the JSL calls the add-in will build on (reading
table scripts, a hidden copy of the table, Fit Model with Run, reading report
tables, panels on report windows, the Profiler with desirability, saved
residuals, Durbin-Watson, Box-Cox, a refit with one effect less) and writes
JMP's answers to `Documents/DOE Analyzer probe/`. Its output becomes test fixtures, so no JSL
is guessed. Instructions are at the top of the file.

## Repository layout

```
src/                      the add-in exactly as JMP loads it (zipped into the .jmpaddin)
  doe_analyzer.jsl        entry point (sections reused by the standalone build)
  jsl/                    config, llm_client, session (turns, consent), table_reader, ui_main
  py/                     doea_core.py (state, stages, consent, payload, replies, view)
                          doea_design.py (table, planned model, scripts), doea_jsl.py (JSL reader)
                          doea_checks.py (data and fit rules), doea_facts.py (report tables -> facts)
                          doea_model.py (reduction), doea_grounding.py (references, claim checks)
                          doea_util.py, doea_llm.py (provider-neutral call, copied from DOE Interviewer)
  connectors/             doea_openai, doea_anthropic, doea_gemini, doea_local
  prompts/                prompts (editable text files)
build/build.py            builds dist/DOEAnalyzer.jmpaddin and dist/DOE_Analyzer_standalone.jsl
tests/                    Python tests, fixtures (recorded and synthetic), stub SDKs, JSL static checks
tools/                    probe_jmp.jsl, sync_llm_layer.py (LLM layer from DOE Interviewer)
.github/workflows/        test + build on every push, release on v* tags
```

## Develop

```bash
python tests/run_all.py     # build + all checks (needs Python 3.10+; `pip install markdown` optional)
python build/build.py       # build only
python tools/sync_llm_layer.py ../DOE-Interviewer --check   # LLM layer still in sync?
```

JMP itself cannot run in CI. `tests/lint_jsl.py` checks the JSL statically
(brackets, strings, JMP raw-string rules, nested comments, undefined
functions, JSL-to-Python calls); behaviour inside JMP needs a manual run.

Release: bump `addinVersion` in `src/addin.def` and the version in
`src/doe_analyzer.jsl`, add a CHANGELOG entry, then tag `vX.Y.Z`.

API keys are never stored in this repository. They live in the model table in
the user profile (`%APPDATA%/DOE Analyzer` or
`~/Library/Application Support/DOE Analyzer`) or in environment variables.
