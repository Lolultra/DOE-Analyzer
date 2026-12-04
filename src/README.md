# DOE Analyzer - user guide

DOE Analyzer guides you through the analysis of a designed experiment in
JMP 19 or JMP Pro 19, like an experienced statistician sitting next to you.
JMP computes every statistic. The add-in checks the results with fixed rules
and decides the next step; a large language model (LLM) explains the results
in the language of your process.

It is the sibling of DOE Interviewer (planning a DOE). The two add-ins are
installed separately; DOE Analyzer can copy DOE Interviewer's model settings
on its first start.

## Status

Version 0.1.0 sets up the window, the model connection and the settings.
Loading a DOE table and the guided analysis arrive in the next versions.

## The analysis path

0. Load the DOE table (made by a JMP DOE platform). The add-in works on a
   hidden copy; your table is not changed.
1. Context: what was the goal, what happened during the runs.
2. Data check: missing values, replicates, centre points, run order.
3. First fit with the model from the table's Model script.
4. Diagnose: lack of fit, outliers, residual checks.
5. Reduce the model: one proposed change at a time; you accept or reject.
6. Interpret the effects in the terms of your process.
7. Optimize with the Prediction Profiler and desirability.
8. Confirmation runs.
9. Next experiment (augment, shift ranges, Bayesian Optimization in JMP Pro).

## Models and API keys

Select a model at the top of the window. The list comes from the model table
in your settings folder:

- Windows: %APPDATA%/DOE Analyzer/model_list.jmp
- macOS: ~/Library/Application Support/DOE Analyzer/model_list.jmp

Use "Configure models..." to edit it. In api_key, paste the key or write
env:NAME to read it from an environment variable. Leave model empty to use
the newest suitable model of the provider (Azure needs the deployment name).
Never share the table: it can hold API keys.

On the first start, if DOE Interviewer's model table exists, DOE Analyzer
offers to copy it. Both tables stay separate afterwards.

The JMP-provided model is reached through the LLM Report Chat endpoint and is
approved for internal demos only; get approval before distributing.

## What the model sees

DOE Analyzer sends to the selected model provider: the design definition
(factor and response names, ranges, units, goals, limits, model terms) and
your answers and notes. Results that JMP computed from your measured data
(model statistics, estimates, p-values, predicted optimum, findings of the
data checks) are sent only after you agree, once per table. The measured
values of runs the checks flag, or the whole data table, are separate
choices, off by default. Graphs are not sent.

Use only a model and provider approved for this information. You are
responsible for this choice and for what you enter.

## Troubleshooting

- Every start-up step is written to the JMP log as "DOE Analyzer: ..."
  (View > Log). A failing step opens a dialog.
- The first start installs the Python packages listed in requirements.txt
  (JMP's Python Status window) and stops; start DOE Analyzer again afterwards.
- Company networks: certificate problems offer the package truststore;
  proxy problems need the environment variable HTTPS_PROXY.
