# Rules vs Gemini

Run on 25 Dec 2026, 19:23 with `python -m evals.compare_models`. Diagnosis uses day 1 of the made-up test world, so the rules start with an advantage there: they were written alongside it. The replies were written separately, in mixed Hindi, Punjabi and English, and no rule was written for them.

| | rules | gemini:gemini-3.5-flash-lite | gemini:gemini-3.8-flash |
|---|---|---|---|
| **Diagnosis** (day 1, same shops) |  |  |  |
| Right | 56 of 78 (72%) | 54 of 78 (69%) | 56 of 78 (72%) |
| Honest "unknown" (sent to a person) | 18 of 78 (23%) | 6 of 78 (8%) | 18 of 78 (23%) |
| Wrong | 4 of 78 (5%) | 18 of 78 (23%) | 4 of 78 (5%) |
| AI failed, rules used instead | - | 3 | 78 |
| Tokens per shop | - | 1,232 in / 224 out | - |
| Seconds per shop | 0.0 | 7.2 | 2.5 |
| AI cost per 1,000 shops diagnosed | 0 | fill prices in config/models.json | fill prices in config/models.json |
| **Reading replies** (23 messages no rule was written for) |  |  |  |
| Cause right | 6 of 23 (26%) | 20 of 23 (87%) | 6 of 23 (26%) |
| Money or credit requests caught | 1 of 3 | 3 of 3 | 1 of 3 |
| False money alarms | 0 | 1 | 0 |
| AI failed, rules used instead | - | 2 | 23 |
| Tokens per message | - | 240 in / 36 out | - |

**Careful about the third column:** `gemini-3.8-flash` timed out on its first 5 calls, so the test stopped calling it and the rules stood in for every shop and message. That column is the rules again, not the stronger model. The fast model also hit "high demand" errors (HTTP 503) on 17 of 92 calls; retries covered most of them, and the rules stood in for 3 shops and 2 messages.

## What I take from this

*(Draft: rewrite in your own words.)*

- **Gemini should read what shops write.** It understood 20 of 23 messages in Hindi, Punjabi, English and mixed, against 6 for the keyword rules, and it caught all 3 requests for money. When it missed, it said "unknown" instead of guessing.
- **The rules should decide why a shop went quiet.** Gemini was wrong 23% of the time against 5%, and said "unknown" only 8% of the time against 23%. Ten of its 18 mistakes were shops whose distributor had moved them, which the rules catch because many shops under one distributor stopped together. Six were shops closed for personal reasons, which no data can show.
- **What surprised me:** the AI's problem wasn't understanding, it was confidence. A wrong reason leads to a wrong action, so in this system "unknown, ask a person" is worth more than a clever guess.
- **Cost:** reading a reply took about 240 tokens in and 36 out. At Eko's scale that is small, but fill in today's prices in `config/models.json` to put a number on it.

So the worker now runs with the rules diagnosing and Gemini reading replies (`--reader gemini`).
