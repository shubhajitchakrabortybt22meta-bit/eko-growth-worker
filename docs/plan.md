# Plan to 27 December

Deadline: **Sunday 27 December 2026**, sent to Abhishek by evening.

## What Abhishek asked for

From his first email:
- [ ] Working prototype and a short demo video (3–4 minutes)
- [ ] GitHub repository with documentation and setup steps
- [ ] The problem, my approach and the workflow architecture
- [ ] A demo of success, and of how the worker handles failures, missing data and exceptions
- [ ] Expected business impact, with assumptions stated
- [ ] What I learnt, what didn't work and what I'd improve

From his second email:
- [ ] Field observations from micro-entrepreneurs in Punjab, and how they changed the design
- [ ] Assumptions, experiments, failures and learnings written down as I go (`docs/build-log.md`)
- [ ] Only anonymised or synthetic data in the prototype

## Day by day (updated 23 Dec after the council review)

| Day | Build (Claude) | You |
|---|---|---|
| **Tue 22** | Milestones 1 and 2 ✅ | |
| **Wed 23** | Milestone 3: follow-up loop, shop replies, learning, 30-day test, honesty check, unseen-reply test ✅ | 1–2 shop chats, a voice note after each. Night: push to GitHub (no `.env`), run Gemini on 30 shops and on the unseen replies |
| **Thu 24** | Fixes from your Gemini run | 2–3 more chats. Night: read and run milestone 3; ask me about anything unclear |
| **Fri 25** | A second set of shops built from your field notes (one cause the rules don't know); model comparison write-up | Reply-all update: what you heard, what changed, repo link, and that you're in Amritsar mainly for a short field job |
| **Sat 26** | README, architecture diagram, impact estimate (simple maths), video script | Dictate your own parts of the README; record the video; check a fresh copy runs; submit; ask for a walkthrough on 28 or 29 Dec |
| **Sun 27** | Spare | Spare |

## If time runs short, cut in this order
1. Model comparison down to one AI model vs the rules-only baseline
2. Streamlit page (terminal output is enough)
3. Extra failure demos beyond the four main ones

Never cut: the follow-up and outcome measurement, the guardrails, the field notes, the honest impact assumptions.
