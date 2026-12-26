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

**Careful with the third column:** `gemini-3.8-flash` timed out on its first 5 calls, so the test stopped calling it and the rules stood in for every shop and message. That column is the rules again, not the stronger model. The fast model also got "high demand" errors (HTTP 503) on 17 of 92 calls. Retries covered most of them, and the rules stood in for 3 shops and 2 messages.

## What I take from this

Gemini is much better at reading what shop owners write. It got 20 of 23 messages right, in Hindi, Punjabi, English and a mix, against 6 for my keyword rules. It caught all 3 requests for money, with one false alarm, and its 3 misses came back as "unknown", never a wrong cause.

But I don't want Gemini deciding why a shop went quiet. It was wrong 23% of the time against 5% for the rules, and said "unknown" only 8% of the time. Ten of its 18 mistakes were shops whose distributor had moved them. The rules catch these because many shops under one distributor stop within days of each other, while Gemini looked at each shop alone and blamed a rival app or the fee. Six more were shops closed for personal reasons, which no data can show.

What surprised me is that the problem wasn't understanding. It was confidence. A wrong reason leads to a wrong action, and when the worker is acting on someone's income, "I don't know, ask the owner" is the better answer.

Later I tried both readers on the owners' real words from the field visits, and the gap closed: in the first run Gemini got 8 of 13 and the rules 9 (build log E14). Real messages are often about something that isn't on the list, like a refund that takes a week, and there Gemini picked a known cause anyway. So an AI reading now only counts in full when the data points the same way.

So the worker runs with the rules deciding and Gemini reading replies (`--reader gemini`). Reading one reply took about 240 tokens in and 36 out, so the cost should be small even at Eko's size. I haven't put a rupee figure on it because the prices in `config/models.json` are still empty. The stronger model timed out that night, so it still needs a proper test.
