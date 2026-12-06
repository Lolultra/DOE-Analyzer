# Notes for Claude

DOE Analyzer is the sibling of DOE Interviewer (Lolultra/DOE-Interviewer, read-only
from here). JMP 19 / JMP Pro 19 only, English JMP first.

## Working rules

- One branch and one pull request per change. Never push or merge to `main`; the
  owner merges. Releases: the owner pushes a `vX.Y.Z` tag, CI builds the release.
- Edit only `src/`, `build/`, `tests/`, `tools/` and the docs. `dist/` is generated;
  never edit or commit it.
- After any change run `python tests/run_all.py`; all checks must pass before committing.
- Version lives in `src/addin.def` (addinVersion) and `src/doe_analyzer.jsl`
  (doea_NS:version); update CHANGELOG.md.
- Never commit API keys, model tables (*.jmp), session files or probe output.

## Never guess JMP syntax

- Use only JSL that is documented, used in working code (DOE Interviewer, LLM Report
  Chat) or recorded by the owner in JMP (red triangle > Save Script > To Script
  Window, or the Enhanced Log). Several bugs came from plausible JSL that failed
  silently in JMP.
- New JSL calls go into tools/probe_jmp.jsl first; the owner runs it and sends the
  output. Recorded scripts and probe output become test fixtures in tests/fixtures/.
- Platform scripts (Fit Model, Profiler, Augment Design ...) are generated only in
  forms a fixture shows; tests check generated commands against the fixtures.

## Design rules

- JMP computes every statistic. Code checks results with rules, decides the stage
  and proposes model changes; the LLM only explains and asks.
- The LLM returns ONE JSON envelope per turn; Python validates it (up to 2 repair
  retries). The model never applies changes itself.
- Numbers in explanations come from JMP only: the model writes fact references,
  the app fills in the values and checks claims (doea_grounding).
- The analysis runs on a hidden copy of the user's table; the user's table is never
  changed.
- What goes to the model is built in one place (doea_core payload builder) and must
  match DATA_NOTICE. Measured values (flagged runs, whole table) only with consent.
- The analysis state is one JSON string held in JSL. Python functions are pure.

## JSL traps (all from real bugs)

- Raw strings `"\[ ... ]\"` end at the FIRST `]\`. Never put Python containing `]\`
  (regexes!) inside a JSL raw string by hand; the build splits embedded files
  automatically. In embedded Python snippets write `chr(93)` instead of a `]` that
  would be followed by a backslash.
- Block comments NEST: never write `/*` inside a `/* ... */` comment or a `//`
  comment (e.g. `prompts/*.txt`), or the rest of the file becomes a comment.
- List literals do NOT evaluate their elements: `{doea_NS:x}` holds the name, not
  the value. Use `Eval List( {...} )` or Insert Into().
- Values that can be expressions (Get Property, Get Script, ...): read them with
  `Name Expr( var )`; referencing the variable evaluates the expression and can
  fail silently (Design Role( Continuous )).
- Numbers from JMP to Python: `As JSON Expr( As List( matrix ) )`, never Char()
  (decimal comma in some JMP languages).

## Windows and dialogs

- Modal windows close only with buttons named "OK"/"Cancel" (JMP adds its own OK
  otherwise): never use custom labels for the closing button of a modal dialog.
- On Close scripts (windows AND data tables) must return 1: 0 cancels the close.
- Schedule() opens JMP's Scheduler window; never use it for UI refreshes.
- Opening or closing data tables while a JSL Wait loop runs is fragile: block those
  actions while a request runs (doea_NS:busy_guard, doea_NS:waiting).
- Never call the LLM synchronously from JSL: use doea_NS:run_async (Python thread +
  Wait( 0.15 ) polling) so JMP stays responsive; guard state-changing handlers with
  doea_NS:busy_guard().
- Screen updates go through doea_NS:refresh_view (one ui_update call, redraws only
  changed sections). Add new view fields to doea_core._SECTION_KEYS or the section
  will not redraw.
- No global window handler (Set Global Window Handler): LLM Report Chat uses it.
  Panels go only on report windows the Analyzer opened.

## Python bridge

- Python Submit is logged by JMP: doea_NS:py wraps it in
  `Log Capture( Python Submit( code, Echo( 0 ) ) )`.
- All JMP add-ins share ONE Python session: every module and connector is prefixed
  `doea_` (DOE Interviewer uses `doei_`). New modules go into the reload list in
  config.jsl (doea_util first).
- Keep Python values returned to JSL (Python Get) to str/int and lists/dicts of those
  (doea_util.jsl_safe). Floats travel as strings.
- Files embedded in the standalone script must stay ASCII (write \u escapes in
  Python source).
- src/pythonPackageCheck_1.0.jsl is JMP's template: keep it unchanged (not linted).
  New Python dependencies go into src/requirements.txt (one package per line, one
  operator, no ranges).
- The LLM layer (py/doea_llm.py, connectors/) is copied from DOE Interviewer with
  tools/sync_llm_layer.py; change it there first, then sync.

## Platform scripting

- DOE tables: the Model script only OPENS the Fit Model launch window; the app adds
  Run and runs it itself.
- DOE dialogs: Response Surface and Mixture open with default factors (set them with
  Change Factor Settings); Make Design( k ) is a list position that depends on the
  factors: never script it.
