# What Eko asked for, and where to find it

Deadline: Sunday 27 December 2026.

## From the first email

| Asked for | Where it is |
|---|---|
| A working prototype | The replay page, `docs/index.html`, shows it at a glance. The code is in `src/`, run with the steps in the README ("Run it") |
| A short demo video (3-4 minutes) | Sent with the submission email |
| GitHub repo with documentation and setup steps | This repo. Needs only Python 3.9 or newer, nothing to install |
| The problem, the approach and the workflow | README: "The problem", "How it works" (diagram) and "What the worker does each day" |
| Success, and how it handles failures, missing data and exceptions | README: "The 30-day test" and "Guardrails". Safety checks: `python -m evals.check_run`. After the 30-day run (`python -m src.run_month`): a shop that recovers, `python -m src.story S177`; missing data, `python -m src.story Gurdaspur`; a shop that tries to give the worker orders, `python -m src.story S050` |
| Expected business impact, with assumptions | README: "Expected business impact" |
| What I learnt, what didn't work, what I'd improve | README: "What didn't work" and "What I'd improve next", and the learnings in `docs/build-log.md` |

## From the second email

| Asked for | Where it is |
|---|---|
| Field observations from micro-entrepreneurs in Punjab | `docs/field-notes.md` and README "Field visits" |
| How they changed the design | README: "What the field changed" and "Second test world". Before and after: `docs/field-test.md` |
| Assumptions, experiments, failures and learnings, written down as I went | `docs/build-log.md` |
| Only synthetic or anonymised data | The shops are made up by `src/simulator.py`. The field notes have no names, numbers or photos |
