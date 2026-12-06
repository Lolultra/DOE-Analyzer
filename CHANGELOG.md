# Changelog

## Unreleased
- TESTING.md: checklist for testing in JMP (what to click, what to expect).
- Fit stages in the core, ready for the JMP side once the probe output is in
  (the window still stops after the data check):
  - fit_plan: the Fit Model scripts still to run (one launch per group of
    responses with the same model; after an accepted change only that
    response).
  - record_fit: report tables -> fact sheets F1, F2, ...; rule checks; with
    saved studentized residuals, outlier rows; cards from the reduce step on,
    with fresh ids after each refit; notes when report rows or tables are
    not matched.
  - report_notes: short lines for the panel on a report window, from JMP's
    numbers only.
  - record_optimum / record_confirmation: best settings from the Profiler
    and confirmation results, checked by rules and sent to the model under
    the results consent.
  - Entering the reduce step computes the cards; moving on with open cards
    is logged.
- "In JMP" steps for every stage in the Analysis path panel (English menu
  names), and the stage prompts now come from the Python core.
- Summary: fits (computed by JMP), best settings, rule-based next experiment.
- tools/probe_jmp.jsl version 2: after the first fit it also tries, on the
  hidden copy, the Profiler with desirability (Maximize Desirability,
  Remember Settings, the profiler's script with the optimum), saved
  studentized residuals and Cook's D, Durbin-Watson, Box-Cox, the fit script
  after these options, the report again (probe_report_after.xml,
  probe_tables_after.txt), and a refit with one effect less written the way
  DOE Analyzer writes it. One run covers most of recordings R7 and R8.
- Review fixes:
  - The consent dialog is asked once per table (declining counts as an
    answer); "What the model may see..." changes the choice at any time and
    shows the current one.
  - Earlier turns in the history keep only the user's words: the analysis
    section is sent fresh with every request (lower cost, no outdated fact
    ids).
  - Numbers the user wrote in earlier answers, and the JMP version, are no
    longer rejected as "typed statistics".
  - A step this version cannot run yet is shown as "arrives in a later
    version" instead of offering a Continue that fails.
  - Tables whose responses have no Response Limits (columns added by hand):
    numeric columns without a design role that hold values are taken as
    responses, with a note to set Response Limits.
  - The model table (opened under its file name) is not offered as a DOE table.
- Export for DOE Interviewer... (bottom row): saves what was learned as a DOE
  Interviewer session (factors with their ranges, responses with goals and
  the measured noise, active effects as expected effects, run notes and
  findings as prior knowledge, the recommended next step). DOE Interviewer
  opens it with Load session... (tested with DOE Interviewer's own reader).
- Rules for the last stages, ready for the Profiler step (doea_next): best
  settings on the edge of the tested range or outside it, low desirability,
  prediction intervals wider than the response limits; confirmation plan and
  check of confirmation results against JMP's prediction interval; next
  experiment (augment to a response surface, extend a range, optimize the
  active factors after screening, replicate, check the measurement, Bayesian
  Optimization in JMP Pro, or confirm and document).
- Import DOE Interviewer session... (DOE table panel): process, objective,
  expected effects, prior knowledge, factor notes, response goals and the
  expected noise come into the context the model sees. The objective becomes
  the goal; the most important response is taken from the importances.
  Notes in the chat: responses planned but not in the table, goals that
  differ between table and interview, the expected noise. The import is kept
  when the table is loaded afterwards.
- Rule check after a fit: residual noise (RMSE) more than twice the noise
  expected in the interview -> warning; below half -> note.
- Data notice: an imported DOE Interviewer session is sent too.

## 0.2.0 - 2026-12-04
Guide window: load a DOE table, context interview, data check.
- Load DOE table...: pick an open table (the current one first) or a file.
  The add-in reads columns, column properties, values, table variables, the
  table script, the Model script and excluded rows; the table is not changed.
  The DOE table panel shows the design, the factors and responses with their
  ranges and goals, and the planned model.
- Context: the model asks one question at a time about the goal, what
  happened during the runs, the most important response and the smallest
  change that matters; answers are kept in the analysis.
- Continue: goes to the next step. Before the data check the add-in asks
  what the model may see from this table: results computed by JMP, values of
  flagged runs, the whole data table (nothing ticked by default). The choice
  is recorded in the session and the summary; a new table asks again.
- Data check: rule-based findings in the Checks panel with a confidence
  banner (low / medium / high); the model explains them and asks about
  flagged runs.
- Preview what is sent: the exact analysis section of every request.
- Summary: Markdown summary of design, context, checks, models, decisions,
  model used and what was sent; Save as Markdown.
- Model changes panel (cards with Accept / Reject) ready for the reduction step.
- Every number in a model reply must be a reference to JMP's results;
  replies with unknown references, wrong claims or typed statistics are sent
  back for repair (up to 2 times).
- Fitting and the later steps follow once tools/probe_jmp.jsl and the
  recordings have verified the JSL they need.

Analysis core in Python (pure functions with tests):
- doea_jsl: a tolerant reader for the JSL that JMP writes into tables (Model
  script, DOE Dialog, table scripts); tested on DOE Interviewer's JMP 19
  recordings.
- doea_design: DOE table -> factors (Design Role, Coding, Factor Changes),
  responses (Response Limits), design type, planned model with its terms
  (RS, Mixture, Random whole plots), parameter count, effect heredity; Fit
  Model script with Run written from the table's own Model script; hidden
  copy script of the table (New Table( ..., Invisible )).
- doea_checks: data checks (missing settings and results, values outside the
  design range, mixture sums, replicates and pure error, centre points, error
  degrees of freedom, unusual runs, skewed responses, split-plot whole plots)
  and rule checks on a fit (error df, model p, lack of fit, RSquare gap,
  heredity, outliers, run-order trend), confidence low / medium / high.
- doea_facts: report tables -> fact sheet per response with references
  (F1.rsq, F1.T3.p, F1.T3.effect); term labels of reports matched to model
  terms (coded, centred, categorical levels).
- doea_model: current model per response; reduction one term at a time
  (largest p above alpha 0.05, strong heredity, ties: higher order first;
  random effects, mixture components and kept terms never removed).
- doea_grounding: references replaced by JMP's values; claims, stray numbers
  and settings outside the tested ranges are checked.
- doea_core: load a table, stages, consent (results, flagged runs, whole
  table), the payload builder (the one place that decides what the model
  sees), preview, request building, reply processing, view, summary.
- Prompts: system_analyzer.txt and a compact version for the JMP-provided
  model.
- Test fixtures: DOE Interviewer's JMP 19 recordings plus synthetic design
  tables and a synthetic report (marked as such) until the probe output and
  the recordings arrive.

## 0.1.0 - 2026-12-04
First skeleton, built on DOE Interviewer 1.11.0:
- Guide window (layout of the design review, option C): chat and answer card
  on the left; DOE table and the analysis path (stages 0 to 9) on the right.
  Loading a table and the guided analysis follow in the next versions.
- Model connection as in DOE Interviewer: model table in the user profile
  (%APPDATA%/DOE Analyzer), connectors for Claude (also in Microsoft Foundry),
  OpenAI, Gemini, Azure OpenAI, company gateways, local models and the
  JMP-provided model; automatic model choice; background requests with
  Cancel; truststore and proxy help.
- First start offers to copy DOE Interviewer's model table, so API keys are
  set up once. Connector names doei_* in a copied table are mapped to doea_*.
- JMP's Python package checker (unchanged template) and requirements.txt.
- AI-use window with the data notice for the Analyzer: results from measured
  data, flagged runs and the whole table are sent only after consent.
- JMP 19 / JMP Pro 19 only.
- tools/probe_jmp.jsl: tries the JSL calls the next versions build on and
  writes JMP's answers to a folder (fixtures for the tests).
- tools/sync_llm_layer.py: copies the LLM layer from a DOE Interviewer
  checkout with the doea_ prefix (all add-ins share one Python session).
