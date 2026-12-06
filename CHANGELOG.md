# Changelog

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
