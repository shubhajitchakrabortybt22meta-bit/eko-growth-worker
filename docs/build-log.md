# Build log

What I assumed, what I tried, what failed and what I learnt, written as I go. Newest entries at the bottom of each section.

## Assumptions

| # | Assumption | Source | Status |
|---|---|---|---|
| A1 | Commission is about Rs 8 per Aadhaar withdrawal, 0.4% of a money transfer, Rs 2 per bill, 2.5% of a recharge | Made up for the prototype. Eko's real rates are private. | Partly broken. Shop C spoke of "5 rupaye" a transaction, below Rs 8. Counter income: A Rs 1,500-2,000 a month, B Rs 6,000-7,000, C Rs 1,000-1,200 before it stopped |
| A2 | Village shops do more Aadhaar withdrawals; Ludhiana shops do more money transfers (migrant workers) | My guess | Confirmed. Village Shop A does mostly withdrawals; Shop B, near Kurali's industrial area, mostly money transfers for migrant workers |
| A3 | A shop counts as dormant after 30 days with no transaction | Eko's own code (udyog-bandhu, `merchant-node.ts`) | Used |
| A4 | An AePS operator with no transaction for 90 days must redo KYC | RBI directions on AePS touchpoint operators, in force since 1 Jan 2026 | Used |
| A5 | Shops go quiet because of rivals' incentives, fees, a narrow product range, their distributor switching, or nobody visiting them | MicroSave study with Eko (2022) | Confirmed and extended. Seen: rates and a monthly fee (B), a distributor who left and no visits (C). New from the field: cash running out (A), app balance running out on Sundays (B), unrefunded failed transactions (A), customers moving to UPI (B) |
| A6 | Withdrawals are higher on days 1–10 of the month, when pensions and benefits arrive | My guess | Confirmed for withdrawals (A: 1st to 7th). Not for money transfers: B is busiest on the 7th to 12th, after factory salaries, and on Sundays |
| A7 | For most shops the payment counter is a side income; the main business is something else. So the worker sees only part of a shop's income. | My guess; Eko's code tracks "share of income through Eko" | Confirmed for most: the counter is 10-15% of A's income and was 5-10% of C's. Shop B is the exception at 60-70% |
| A8 | Micro-entrepreneurs without a payment counter would add one, or resell products for commission, if the worries (cash, fraud, training) were handled | My guess | Confirmed, with conditions. D would do bill payments but not cash, and fears wrong-account transfers. E would start, but fears a frozen account and wants training and the machine's cost |
| A9 | How shops react to each action (the chances in `config/world.json`), e.g. a support call fixes a broken device 70% of the time | Made up for the 30-day test | Still made up. Field hints: a dead device needs a visit, not a call (C); A and B prefer calls; only E prefers WhatsApp |
| A10 | Sundays are quiet: the test world cuts Sunday business to 55% | My guess | Broken for money transfers near factories: Shop B's Sundays are among his busiest. The second test world now has busy Sundays for transfers (E13) |
| A11 | The cheapest step (a WhatsApp) is the right first step | My design | Partly broken. A and B want a call, C and D a visit; only E prefers WhatsApp. Changed: a dead device skips the WhatsApp guide, and cash and balance problems start with a call (E13) |

## Experiments

**E1 (22 Dec): do the detection rules find the right shops?**
Ran the rules on 200 fake shops and scored them against the hidden truth.
Result: 198 of 200 right. They found both distributors that moved their shops (D07, D10), the district-wide dip in Sangrur, and the data outage in Gurdaspur.

**E2 (22 Dec): does a "logins dropped" rule catch early disengagement?**
Flagged shops still transacting but opening the app much less.
Result: at 0.6 it caught the one missed competitor shop but wrongly flagged 2 healthy shops. At 0.5 it caught nothing new and wrongly flagged 1 healthy shop. **Switched off.** A login drop alone is too noisy for small shops.

**E3 (22 Dec): what if we skip the district checks?**
Turned off the data-outage check.
Result: all 25 Gurdaspur shops were flagged as "stopped", including 23 healthy ones whose data simply didn't arrive. The worker would have messaged 23 shopkeepers about a problem that was ours.

**E4 (22 Dec): how good is the rules diagnosis?**
Ran one working day and scored the top cause for the 80 shops it diagnosed.
Result: 57 right (71%), 18 honest "unknown" (22%), 5 wrong (6%). Most "unknowns" are shops that stopped for personal reasons or moved to another app; transaction data can't show either, so the worker calls to ask instead of guessing. The 5 wrong ones are mostly shops where two stories overlap, e.g. a shop that stopped for personal reasons in the same week its distributor's shops left.

**E5 (22 Dec): does the AI path work end to end?**
No internet in my build environment, so I ran the full day with a pretend model that answers in the same format, and broke one of its answers on purpose.
Result: 80 shops diagnosed, the broken answer was retried and accepted the second time. The instructions are about 700 tokens and each shop's context about 300, so a day for 80 shops is roughly 80,000 tokens.

**E6 (23 Dec): does the full loop work for 30 days?**
Half the shops, picked at random, were left alone as a comparison group. The worker looked after the rest for 30 days: acting, checking back, learning and handing over. Only shops that needed attention on day 1 are counted.
Result (after the F13 fix): 17 of 25 stopped shops were transacting again by day 30, against 5 of 17 in the comparison group. Monthly commission per shop rose by Rs 598, against a fall of Rs 3. The actions cost Rs 4,821 for the month, most of it 14 field visits. (Before F13 the same run said 20 of 25 against 7 of 17; see E10 for why a single run moves this much.)
**These numbers come from shop reactions I made up (A9).** They show the loop works. They don't show how much real income it would add.

**E7 (23 Dec): when the worker says an action worked, is it right?**
Only a simulation can check this, because it knows the truth.
Result: when it said an action worked, the shop had really recovered 38 of 41 times. When it said an action didn't work, it was right 50 of 53 times. The first version of the loop was much worse; see F9 to F11.

**E8 (23 Dec): can keyword rules read shop messages they've never seen?**
The keyword reader scored 29 of 29 on the pretend replies, but I wrote both the replies and the keywords. So I wrote 23 new messages in other words, in Punjabi and Hindi script, and in English (`evals/unseen_replies.json`).
Result: it named the right cause for **0 of 17** messages that had one, and caught **1 of 3** requests for money or credit. Reading messages is where AI should earn its place. Next: run the same test with Gemini.

**E9 (23 Dec): a stricter rule for fingerprint failures.**
Changed the rule so that one bad week only counts if it had at least 20 attempts, or if the week before was bad too.
Result: day-1 detection stayed at 198 of 200. The healthy shop flagged by chance (F2) is no longer flagged, but one small shop with a real device problem is now caught a week later. Over 30 days, false success claims fell from 8 to 5. I kept the change; it's a trade-off.

**E10 (23 Dec): how much does one 30-day run move by chance?**
Fixing F13 changed only Gurdaspur's numbers, yet the headline moved from 20 of 25 to 17 of 25. Any change reshuffles the random draws: which shops are in the comparison group, and how each shop reacts. So I ran the 30 days eight times with different draws (`python -m src.run_month --seeds 8`).
Result: stopped shops transacting again were 52% to 77% with the worker, against 4% to 48% in the comparison group. The worker did better in all 8 runs, but in one run it was nearly a tie (52% against 48%). A single run is not a measurement. The range is the honest number, and a real pilot needs enough shops to see through this noise.

**E11 (25 Dec): rules vs Gemini, on the same shops and the same messages.**
`python -m evals.compare_models` on my laptop with `gemini-3.5-flash-lite`. Reading 23 shop replies no rule was written for: Gemini 20 right, rules 6; money requests caught 3 of 3 against 1 of 3, with one false alarm (which only sends a message to a person). Diagnosing 78 shops on day 1: Gemini 69% right, 23% wrong, 8% "unknown"; rules 72% right, 5% wrong, 23% "unknown". Ten of Gemini's 18 wrong answers were shops whose distributor had moved them: it said rival app or fees. Six were shops closed for personal reasons, where the data can't show the reason and the honest answer is "unknown". Decision: Gemini reads replies, the rules diagnose (`--reader gemini`). The stronger model (`gemini-3.8-flash`) timed out on its first 5 calls, so the test skipped it; the fast model also got "high demand" errors (HTTP 503) on 17 of 92 calls, which the retries and the rules fallback covered.

**E12 (late Dec): five shop visits.**
A friend and I visited five shop owners around Kurali (Mohali district) and Khuda Ali Sher (near Chandigarh). Two have a working payment counter (A in a village, mostly withdrawals; B near Kurali's factories, mostly money transfers), one stopped using his (C), and two don't have one (D, E). We asked the questions in `docs/field-guide.md` and showed each owner one of the worker's WhatsApp messages. No names, numbers or photos were taken. Notes: `docs/field-notes.md`.
What surprised me: the problems that stop business are cash and app balance, not motivation; trust is lost over failed transactions and calls nobody answers, not over commission; and none of the owners would have acted on my messages as written (F15).

**E13 (26 Dec): the field problems in a second test world, before and after changing the worker.**
I first added the five problems from the visits to a second test world (`config/field_world.json`), without changing the worker, and ran it. Then I changed the worker and ran the same world again. `python -m evals.check_field` does both runs: one with the new checks switched off, one with them on.
Before: cash running out on rush days, 0 of 8 shops noticed. App balance running out on Sundays, 0 of 6. Failed transfers with slow refunds, 3 of 6 noticed, all 3 given a wrong reason, and one got an offer for a new product. Customers moving to UPI, 0 of 6. Dead device with nobody to call, 2 of 5 noticed, one put down to a rival app.
The change: four checks. (1) Withdrawals that don't rise on rush days (1st to 10th) the way they do at other shops in the district, compared within the same month. (2) Sunday money transfers far below other shops' while the shop is open for everything else. (3) Transfers failing far more often than across the network. (4) Withdrawals stopped dead while the rest of the shop carries on, with the days left before KYC lapses. Two new causes (cash shortage, balance shortage) start with a call to the owner, then a task for the area team and distributor to help with cash before the 1st or a top-up before Sundays and holidays. A person approves that task. A dead device skips the WhatsApp guide and goes to a support call. Failed transfers get "unknown, ask the owner", because no cause in the playbook fits.
After: cash shortage 4 of 8 noticed, all 4 named right. Balance shortage 4 of 6, all named right. Failed transfers 4 noticed, 3 honest "unknown", 1 rival-app guess, no wrong step. Dead device 3 of 5, all named right. UPI 0, on purpose (L13). In both runs, no shop without one of these problems was flagged. The misses are mostly small shops, where a flat rush day can be chance.
The normal test world didn't change: detection 198 of 200, diagnosis 56 right, 18 unknown, 4 wrong, all safety checks pass, 30 days 17 of 25 against 5 of 17, and the 8-run range is the same.
How I tried to keep this honest: I set each threshold on the normal test world (no healthy shop flagged in 8 worlds, each checked on 5 different mornings) before counting what it caught in the field world, and I didn't change the field world after writing the checks. But I built the field world myself from my notes, so it is my picture of these problems, not real data.

## Failures

**F1:** S007 (a small shop losing business to a rival) was missed. Its earnings fell to 75% of last month and 67% of three months ago, just above both thresholds (75% and 65%). Slow declines in small shops can hide under the thresholds.

**F2:** S112 (a healthy small shop) was flagged for fingerprint failures: 5 of 16 withdrawals failed in one week, by chance. With few attempts, failure rates jump around. I kept the rule because the action is cheap and harmless (a message asking whether the device works), but it's a known false alarm.

**F3:** While testing, an unexpected error from the AI call (like a dropped connection) crashed the whole daily run. One bad network moment shouldn't stop the worker for all shops. Now any AI error falls back to the rules answer for that shop, and there's a test for it.

**F4:** The first version treated "only 15 calls a day" the same as a safety rule and marked 27 calls as "denied". It also used today's call limit for actions only waiting for approval, so plan reviews for fee-burden shops never reached a person. Split the two: safety rules deny, team capacity defers to tomorrow (most valuable shops first), and approval requests have their own daily limit.

**F5:** Re-running the same day reset the daily limits, so 22 actions that should have waited for tomorrow went through on the second run. The limits were counted in memory, and a fresh start forgot them. Now the harness counts today's usage from its own records when it starts, so a re-run or a restart after a crash can't get round the limits. There's a test for it.

**F6:** Follow-ups were checked too early. A support call fixed a device 1–4 days later, but the check five days after the call looked at failures over the last seven days, mostly from before the fix. Working calls looked like failures (0 of 7). Now every check waits for a full week of data after the action could have worked.

**F7:** Approved actions got lost. When a person approved a field visit, the daily limit for that shop was already used up by the approval request itself, so the visit was blocked. The next day the worker asked again. Shop S130 was approved eight days running and never contacted. Now approved actions skip that count, wait in line if the team is busy, and run first the next morning. The worker also waits while a person is deciding.

**F8:** The same alert went out every day. The partnerships team got the same distributor alert 19 times in 30 days. Now an action isn't repeated while the last one is still waiting for its follow-up, so reminders go out weekly while the problem lasts.

**F9:** The calendar counted as success. Pensions and benefits arrive early in the month and lift every shop, so follow-ups in early January credited actions for the pension rush. Now each shop is compared with how a normal shop did the same week.

**F10:** A long slowdown stopped looking like a slowdown. The area check compared the last two weeks with the four weeks before. After about three weeks, Sangrur's slowdown was the new normal, so the check stopped flagging it. Then the worker blamed rival apps for individual Sangrur shops, sent them reminders, and took credit when the whole district recovered. Now the area check also compares with three months ago.

**F11:** Lucky shops made the worker look good. A healthy shop with a chance bad week got a device tip, then went back to normal on its own, and the worker counted it as a success. Over 30 daily checks, these chance flags add up. A rule that's 99% right on one day is still wrong for several shops in a month. See E9.

**F12:** My own test mistake. I scored day-1 detection on data the 30-day test had already extended, and got 66%. Now the scoring script refuses to run on the wrong data.

**F13:** A data outage came back as a fake slowdown. Gurdaspur's data was missing for three days (18 to 20 Dec). On day 1 the worker handled it well: no shop there was contacted and the data team was told. But the missing days were counted as zero earnings, so for the next two weeks Gurdaspur looked like it was earning 25% less than usual, and the worker sent the regional team two wrong "area slowdown" notes. Found on 23 Dec by printing one district's full story (`python -m src.story Gurdaspur`); the overall scores didn't show it. Now days when most of a district's shops open the app but show no transactions are treated as missing, not zero, and left out of every comparison. There are tests for it.

**F14:** The free Gemini tier was unreliable on 25 Dec: HTTP 503 "high demand" errors on the fast model and timeouts on every call to the stronger one. Nothing broke, because every AI call has a rules fallback, but it means the AI columns can quietly become rules. The comparison now prints a progress line every 10 calls, stops calling a model after its first 5 calls all fail, and says in the results when the rules stood in.

**F15 (late Dec):** My messages would have been ignored. I showed each owner one of the worker's WhatsApp messages, and none would have acted on it as written. B wanted to know who was writing first ("Pehle batao kaunsi company ho"), and the Rs 1,200 in the message wasn't his business at all. C: "'Kya kuch badla hai' likhoge to ignore, tumhe pata hona chahiye." D wanted to know how many bills it takes and how long each one takes, not just an earnings number. A said a HELP reply is only worth it if the call comes the same day, and that anything with a link or OTP is fraud. So every message now says it is from Eko and who, uses the shop's own numbers (how many withdrawals failed out of how many; last week against a usual week), names the likely problems instead of asking "has something changed?", promises a call within 24 hours, and says Eko never asks for an OTP, PIN or link. New-service offers give the number of transactions a day, minutes per transaction and the setup cost, and offer a visit to show how it works. I haven't tested the new messages with owners yet.

**F16 (26 Dec):** The first versions of the new checks flagged healthy shops by bad luck. On one test world they looked clean. On 8 worlds, each checked on 5 different mornings, the transfer-failure check flagged 4 healthy shops, the Sunday check 2, and the cash check flagged shops that had stopped for a while or had a device problem in the middle of the 12 weeks. The dead-device check fired on shops that had just come back from a full stop. Fixes: rush days are compared with the rest of the same month; only shops open on 85% of days are judged; a pattern is flagged only if it would happen by chance less than once in 100,000 checks; and a dead device counts only if the rest of the shop kept going on at least 10 of the last 14 days. After the fixes: no false flags in those 40 mornings, and the 30-day run is unchanged. Same lesson as F11: a check run on 200 shops every day meets bad luck often.

## Learnings

**L1:** Detection on our own fake data is easy, because we wrote both the data and the rules. 99% here doesn't mean 99% on real data. The harder and more honest tests are the diagnosis and whether interventions actually work.

**L2:** Check groups before individuals. A district-wide or distributor-wide pattern explains many shops at once, and missing it leads to wrong actions (see E3).

**L3:** "Unknown" is a useful answer. When the data can't tell why a shop stopped, a confident guess leads to the wrong message. Asking costs one call.

**L4:** Safety limits and capacity limits are different things. A safety limit (no consent, broken data) means never. A capacity limit (calls per day) means later, and the order matters.

**L5:** The follow-up is where an AI worker can fool itself: busy weeks, areas recovering, lucky shops. Without a comparison, it reports success it didn't cause. The honesty check (E7) exists only in the simulation. In real life, the comparison group has to do that job.

**L6:** Keyword rules look perfect on messages I wrote and fail on real-sounding ones (E8). That's where AI earns its place. Safety can't depend on keywords alone: money requests have to be caught by the AI *and* the keywords, and a person should check a sample.

**L7:** The learning table still credits the worker for shops that came back on their own, for example after a family event. Next improvement: hold back a few shops for each action, not just one comparison group overall, so each action's real effect can be measured.

**L8:** Look at single stories, not just totals. The Gurdaspur bug (F13) was invisible in every score and obvious in one district's timeline. And missing data is not zero: the same mistake would make a bank-server outage look like shops slowing down.

**L9:** One simulated month is noisy (E10). Report ranges, not a single number, and size a real pilot so the difference is bigger than the noise.

**L10:** Use each tool for what it's good at. The AI is much better at reading messy, mixed-language messages; fixed rules are better at deciding, because they say "unknown" when the data can't tell and the AI tends to guess. In a system that acts on people's earnings, a confident wrong reason is worse than "unknown".

**L11:** The field changed what the worker looks at, not just how it talks. Cash and app balance running out never show in a shop's total earnings, so no amount of tuning the old checks would have found them. I had to ask.

**L12:** Cheapest-first isn't always right. A dead device needs a person, not a WhatsApp guide, and two of the owners said they answer calls, not messages. The first step should depend on the problem and the shop. And finding more problems costs team time: in the second test world, most of the new calls waited for the team's daily limit.

**L13:** Not every problem is the worker's to fix. Customers moving to UPI is a product question for Eko. The worker can't see it yet, and it shouldn't message the shop about it. It belongs in a monthly report to the product team, by area.
