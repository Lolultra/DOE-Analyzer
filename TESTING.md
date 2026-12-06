# Testing DOE Analyzer in JMP

A checklist for the owner and colleagues: what to click, what you should see.
Nothing here can run in CI; every box needs JMP 19 or JMP Pro 19 (English
menus first).

The numbers in brackets are the pull requests that bring a feature. PRs #2
to #5 were merged into each other's branches and reach `main` with PR #6.

Report a problem with: what you clicked, a screenshot, and the lines starting
with `DOE Analyzer:` from the JMP log (View > Log). For a failing start-up
step, the dialog names the step.

## 0. Get the build

- [ ] Open the newest pull request on GitHub, then the Checks / Actions run,
      and download the artifact (`DOEAnalyzer.jmpaddin` and
      `DOE_Analyzer_standalone.jsl`).
- [ ] Install the `.jmpaddin` (double-click) or open the standalone `.jsl`
      and run it (Ctrl+R). Start from Add-Ins > DOE Analyzer.

## 1. Start (#1)

- [ ] First start: JMP's Python package check runs; if it installs packages
      it asks you to start again. Second start opens the window.
- [ ] If DOE Interviewer's model table exists: a dialog offers to copy it.
      OK -> the model list shows the same models; Cancel -> the default list.
- [ ] The "AI use" window appears once (unless "Do not show this again").
- [ ] Select a model: the status turns green, the chat names the model in use.
- [ ] Configure models... opens the model table; closing it reloads the list.
- [ ] Help shows the user guide; About AI use shows the notice again.

## 2. Load a DOE table (#2, #3)

Use a DOE table with results. No real data at hand: make a Custom Design in
JMP and use Simulate Responses.

- [ ] Load DOE table... lists the open tables (the current one first, never
      the model table). Pick the DOE table.
- [ ] The DOE table panel shows: design type, runs, factors with ranges and
      units, responses with goals and limits, the planned model.
- [ ] The Checks panel shows a confidence banner and findings (for example
      centre points, missing results, run order). Errors are red.
- [ ] Your table is unchanged (no new columns, no saved scripts).
- [ ] With a model connected, the chat greets you, describes the design in
      one sentence and asks the first question.

## 3. Context and consent (#3, #7)

- [ ] Answer 2 or 3 questions. Options appear as radio buttons or check
      boxes when the model offers them.
- [ ] Continue opens "share results with the model?": nothing is ticked.
- [ ] Leave everything unticked, OK: the step moves to Data check; the
      DOE table panel says results are not sent. Preview what is sent shows
      `"not_sent"` with the reason.
- [ ] What the model may see... opens the same dialog and shows the current
      choice. Tick results, OK: the chat confirms; Preview now lists the
      data-check findings.
- [ ] Tick "Values of flagged runs": Preview shows those rows with values.
      Tick "The whole data table": Preview shows every row.
- [ ] Load another table: the dialog is asked again for the new table.

## 4. Data check (#3, #9)

- [ ] The model explains the findings in plain words and asks about flagged
      runs. It never types statistics as numbers it did not get from JMP
      (replies with such numbers are repaired automatically; see the log for
      "repair request").
- [ ] The Continue line says the next step arrives in a later version.
- [ ] The "In JMP" lines under Analysis path show what to look at in JMP.

## 5. Sessions, summary, Interviewer (#3, #4, #5)

- [ ] Summary shows design, context, checks, decisions and what was sent;
      Save as Markdown writes a file.
- [ ] Save session... and Load session... restore chat, step and panels.
- [ ] Import DOE Interviewer session... (a session saved by DOE Interviewer):
      the chat lists what was imported; the goal is filled in.
- [ ] Export for DOE Interviewer...: saves a file; DOE Interviewer's
      Load session... opens it with the factors, responses and findings.

## 6. Probe (tools/probe_jmp.jsl, version 2: #8)

- [ ] Open a DOE table with results, click into it, open the probe and run
      it. It asks before it starts; your table is not changed.
- [ ] At the end it names a folder (Documents/DOE Analyzer probe). Zip it
      and send it, with a screenshot of the first Fit Least Squares window
      (two small "DOE Analyzer probe" panels and the Prediction Profiler).
- [ ] Failed steps are expected: they tell which JSL to build on.

## Known limits of this version

- The window stops after the data check: fitting, the report panels and the
  later steps follow once the probe output and the recordings are in.
- Only tables made by JMP DOE platforms are supported.
