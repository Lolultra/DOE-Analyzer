# Changelog

## Unreleased
Analysis core in Python (not used by the window yet; pure functions with tests):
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
