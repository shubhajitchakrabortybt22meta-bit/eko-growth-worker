# Build log

What I assumed, what I tried, what failed and what I learnt, written down as I went. Newest entries are at the bottom of each section.

"I" in this log means me working with Claude. Claude wrote almost all of the code and ran most of the tests. `docs/how-this-was-built.md` says which decisions were mine.

## Assumptions

| # | Assumption | Source | Status |
|---|---|---|---|
| A1 | Commission is about Rs 8 per Aadhaar withdrawal, 0.4% of a money transfer, Rs 2 per bill and 2.5% of a recharge | Made up for the prototype. Eko's real rates are private. | Partly broken. Shop C talked about "5 rupaye" a transaction, below Rs 8. Counter income: A Rs 1,500-2,000 a month, B Rs 6,000-7,000, C Rs 1,000-1,200 before it stopped |
| A2 | Village shops do more Aadhaar withdrawals; Ludhiana shops do more money transfers (migrant workers) | My guess | Confirmed. Shop A in the village does mostly withdrawals; Shop B, near Kurali's industrial area, mostly sends money home for migrant workers |
| A3 | A shop counts as dormant after 30 days with no transaction | Eko's own code (udyog-bandhu, `merchant-node.ts`) | Used |
| A4 | An AePS operator with no transaction for 90 days must redo KYC | RBI directions on AePS touchpoint operators, in force since 1 Jan 2026 | Used |
| A5 | Shops go quiet because of rivals' incentives, fees, a narrow product range, their distributor switching, or nobody visiting them | MicroSave study with Eko (2022) | Confirmed, and there's more. Seen: rates and a monthly fee (B), a distributor who left and no visits (C). New from the field: cash running out (A), app balance running out on Sundays (B), failed transactions never refunded (A), customers moving to UPI (B) |
| A6 | Withdrawals are higher on days 1-10 of the month, when pensions and benefits arrive | My guess | Confirmed for withdrawals (A: 1st to 7th). Not for money transfers: B is busiest on the 7th to 12th, after factory salaries, and on Sundays |
| A7 | For most shops the payment counter is a side income and the main business is something else, so the worker sees only part of a shop's income | My guess; Eko's code tracks "share of income through Eko" | Confirmed for most. The counter is 10-15% of A's income and was 5-10% of C's. Shop B is the exception at 60-70% |
| A8 | Micro-entrepreneurs without a payment counter would add one, or resell products for commission, if their worries (cash, fraud, training) were handled | My guess | Confirmed, with conditions. D would do bill payments but not cash, and worries about money going to the wrong account. E would start, but fears a frozen account and wants training and the machine's price |
| A9 | How shops react to each action (the chances in `config/world.json`), for example a support call fixes a broken device 70% of the time | Made up for the 30-day test | Still made up. Hints from the field: a dead device needs a visit, not a call (C); A and B prefer calls; only E prefers WhatsApp |
| A10 | Sundays are quiet: the test world cuts Sunday business to 55% | My guess | Broken for money transfers near factories: Sundays are among Shop B's busiest days. The second test world now has busy Sundays for transfers (E13) |
| A11 | The cheapest step (a WhatsApp) is the right first step | My design | Partly broken. A and B want a call, C and D a visit; only E prefers WhatsApp. Changed: a dead device now skips the WhatsApp guide, and cash and balance problems start with a call (E13) |

## Experiments

**E1 (22 Dec): do the detection rules find the right shops?**
I ran the rules on 200 fake shops and scored them against the hidden truth.
Result: 198 of 200 right. They found both distributors that moved their shops (D07 and D10), the district-wide dip in Sangrur and the data outage in Gurdaspur.

**E2 (22 Dec): does a "logins dropped" rule catch shops drifting away early?**
This flagged shops that still transacted but opened the app much less.
Result: at 0.6 it caught the one competitor shop that was missed, but it also flagged 2 healthy shops. At 0.5 it caught nothing new and flagged 1 healthy shop. I switched it off. A drop in logins on its own is too noisy for small shops.

**E3 (22 Dec): what if we skip the district checks?**
I turned off the data-outage check.
Result: all 25 Gurdaspur shops were flagged as "stopped", including 23 healthy ones whose data just hadn't arrived. The worker would have messaged 23 shopkeepers about a problem that was ours.

**E4 (22 Dec): how good is the rules diagnosis?**
I ran one working day and scored the top cause for the 80 shops it diagnosed.
Result: 57 right (71%), 18 "unknown" (22%), 5 wrong (6%). Most of the "unknowns" are shops that stopped for personal reasons or moved to another app. Transaction data can't show either, so the worker calls to ask instead of guessing. The 5 wrong ones are mostly shops where two stories overlap, like a shop that closed for personal reasons in the same week its distributor's shops left.

**E5 (22 Dec): does the AI path work end to end?**
I couldn't call Gemini yet at this point, so I ran the full day with a pretend model that answers in the same format, and broke one of its answers on purpose.
Result: 80 shops diagnosed, and the broken answer was retried and accepted the second time. The instructions are about 700 tokens and each shop's details about 300, so a day for 80 shops is roughly 80,000 tokens.

**E6 (23 Dec): does the full loop work for 30 days?**
Half the shops, picked at random, were left alone as a comparison group. The worker looked after the rest for 30 days: acting, checking back, learning and handing over. Only shops that needed attention on day 1 are counted.
Result (after the F13 fix): 17 of 25 stopped shops were transacting again by day 30, against 5 of 17 in the comparison group. Monthly commission per shop went up by Rs 598, against a fall of Rs 3. The actions cost Rs 4,821 for the month, most of it for 14 field visits. Before F13 the same run said 20 of 25 against 7 of 17; E10 explains why one run moves this much.
These numbers come from shop reactions I made up (A9). They show the loop works. They don't show how much real income it would add.

**E7 (23 Dec): when the worker says an action worked, is it right?**
Only a simulation can check this, because it knows the truth.
Result: when it said an action worked, the shop had really recovered 38 of 41 times. When it said an action didn't work, it was right 50 of 53 times. The first version of the loop was a lot worse; see F9 to F11.

**E8 (23 Dec): can keyword rules read shop messages they've never seen?**
The keyword reader scored 29 of 29 on the pretend replies, but the replies and the keywords were written together, so of course they matched. So I wrote 23 new messages in different words, in Punjabi and Hindi script and in English (`evals/unseen_replies.json`).
Result: it named the right cause for 0 of the 17 messages that had one, and caught only 1 of 3 requests for money or credit. Reading messages is the job where AI should help most. Next step: the same test with Gemini.

**E9 (23 Dec): a stricter rule for fingerprint failures.**
I changed the rule so that one bad week only counts if it had at least 20 attempts, or if the week before was bad too.
Result: day-1 detection stayed at 198 of 200. The healthy shop flagged by chance (F2) is no longer flagged, but one small shop with a real device problem is now caught a week later. Over 30 days, false success claims fell from 8 to 5. I kept the change. It's a trade-off.

**E10 (23 Dec): how much does one 30-day run move by chance?**
Fixing F13 only changed Gurdaspur's numbers, but the headline still moved from 20 of 25 to 17 of 25. Any change reshuffles the random draws: which shops land in the comparison group and how each shop reacts. So I ran the 30 days eight times with different draws (`python -m src.run_month --seeds 8`).
Result: stopped shops transacting again were 52% to 77% with the worker, against 4% to 48% in the comparison group. The worker did better in all 8 runs, but one run was nearly a tie (52% against 48%). One run is not a measurement. The range is the number to report, and a real pilot needs enough shops to see past this noise.

**E11 (25 Dec): rules vs Gemini, on the same shops and the same messages.**
I ran `python -m evals.compare_models` on my laptop with `gemini-3.5-flash-lite`. On the 23 shop replies no rule was written for, Gemini got 20 right and the rules 6. Gemini caught 3 of 3 money requests against 1 of 3, with one false alarm (which only sends the message to a person). Diagnosing 78 shops on day 1: Gemini 69% right, 23% wrong, 8% "unknown"; the rules 72% right, 5% wrong, 23% "unknown". Ten of Gemini's 18 wrong answers were shops whose distributor had moved them, and it said rival app or fees. Six were shops closed for personal reasons, where the data can't show the reason and "unknown" is the right answer.
Decision: Gemini reads the replies and the rules diagnose (`--reader gemini`). The stronger model (`gemini-3.8-flash`) timed out on its first 5 calls, so the test skipped it. The fast model also got "high demand" errors (HTTP 503) on 17 of 92 calls, which the retries and the rules fallback covered.

**E12 (late Dec): five shop visits.**
A friend and I visited five shop owners around Kurali (Mohali district) and Khuda Ali Sher (near Chandigarh). Two have a working payment counter (A in a village, mostly withdrawals; B near Kurali's factories, mostly money transfers), one stopped using his (C), and two don't have one (D and E). We asked the questions in `docs/field-guide.md` and showed each owner one of the worker's WhatsApp messages. We didn't take names, numbers or photos. Notes: `docs/field-notes.md`.
What surprised me most: what stops business is cash and app balance, not motivation. Trust is lost over failed transactions and calls nobody answers, not over commission. And none of the owners would have acted on my messages as written (F15).

**E13 (26 Dec): the field problems in a second test world, before and after changing the worker.**
First I added the five problems from the visits to a second test world (`config/field_world.json`) and ran it without touching the worker. Then I changed the worker and ran the same world again. `python -m evals.check_field` does both runs, one with the new checks switched off and one with them on.
Before: cash running out on rush days, 0 of 8 shops noticed. App balance running out on Sundays, 0 of 6. Failed transfers with slow refunds, 3 of 6 noticed, all 3 given a wrong reason, and one was sent an offer for a new product. Customers moving to UPI, 0 of 6. Dead device with nobody to call, 2 of 5 noticed, and one of those was put down to a rival app.
The change was four checks:
1. Withdrawals that don't rise on rush days (1st to 10th) the way they do at other shops in the district, compared within the same month.
2. Sunday money transfers far below other shops' while the shop is open for everything else.
3. Transfers failing much more often than across the network.
4. Withdrawals stopped dead while the rest of the shop carries on, with the days left before KYC lapses.

Two new causes, cash shortage and balance shortage, start with a call to the owner. Then comes a task for the area team and distributor, to help with cash before the 1st or a top-up before Sundays and holidays, and a person approves that task. A dead device skips the WhatsApp guide and goes to a support call. Failed transfers get "unknown, ask the owner", because no cause in the playbook fits.
After: cash shortage 4 of 8 noticed, all 4 named right. Balance shortage 4 of 6, all named right. Failed transfers 4 noticed, 3 "unknown", 1 rival-app guess, no wrong step. Dead device 3 of 5, all named right. UPI still 0, on purpose (L13). In both runs, no shop without one of these problems was flagged. Most of the misses are small shops, where a flat rush day can be chance.
The normal test world didn't change: detection 198 of 200; diagnosis 56 right, 18 unknown, 4 wrong; all safety checks pass; 30 days 17 of 25 against 5 of 17; and the same 8-run range.
To keep this fair, I set each threshold on the normal test world (no healthy shop flagged in 8 worlds, each checked on 5 different mornings) before counting what it caught in the field world, and I didn't change the field world after writing the checks. Still, I built the field world from my own notes, so it is my picture of these problems, not real data.

**E14 (26 Dec): Gemini on the owners' real words.**
On my laptop I ran the second test world with Gemini reading the replies (`python -m evals.check_field --reader gemini`, first run at 17:38). On the 13 things the owners actually said, Gemini got 8 right and the keyword rules 9. That is a very different picture from E11, where Gemini got 20 of 23 against 6 on messages I had written myself.
- On the 7 quotes about a problem the worker knows, Gemini got 6 and the rules 3. It understood the question about rates, the worn fingerprints and the RD that had run out.
- On the 6 where "unknown" (or one of the new cash and balance causes) was the right answer, Gemini got 2 and the rules 6. Gemini read a refund complaint as a device problem, customers moving to UPI as a rival app, a doubt about an offer as a fee problem, and a balance problem as a cash problem. The rules mostly said "unknown", which was right.

In that run, the shop with the refund complaint was sent a device support call (F17). A later clean run (18:09) gave Gemini exactly the same answers on all 13 quotes, so this isn't chance.

**E15 (26 Dec): the 30 days again, after two fixes and with the whole group counted.**
Two fixes (F19 and F20) changed how the worker behaves, so I ran all 8 months again. This time I also counted every shop in each group, not only the ones in trouble, because Eko's brief asks for month-on-month growth of the whole portfolio.
Result, all 8 runs together: 110 of 169 stopped shops (65%) were transacting again with the worker, against 55 of 167 (33%) without it. Single runs were 52% to 74% against 16% to 52%. The worker did better in 7 runs and tied in one. The whole group's commission grew 11.3% month on month with the worker and 2.5% without it. The actions cost about Rs 3,800 a month for 100 shops. The run shown by default gives 17 of 25 against 6 of 17, and it is the one closest to the average.
Day-1 detection (198 of 200) and diagnosis (56 right, 18 unknown, 4 wrong) didn't change, and neither did what the field test finds. These numbers replace the ones in E6, E7 and E10, which I left as they were. They still come from shop reactions I made up, and these runs used rules only, no AI.
The growth side is weak: the message about a new service worked 14 of 85 times.

## Failures

**F1:** S007, a small shop losing business to a rival, was missed. Its earnings fell to 75% of last month and 67% of three months ago, just above both thresholds (75% and 65%). Slow declines in small shops can hide under the lines.

**F2:** S112, a healthy small shop, was flagged for fingerprint failures because 5 of its 16 withdrawals failed in one week, by chance. With few attempts, failure rates jump around. I kept the rule because the action is cheap and harmless (a message asking whether the device works), but it's a known false alarm.

**F3:** During testing, an unexpected error from the AI call (like a dropped connection) crashed the whole day's run. One bad moment on the network shouldn't stop the worker for every shop. Now any AI error falls back to the rules answer for that shop, and there's a test for it.

**F4:** The first version treated "only 15 calls a day" like a safety rule and marked 27 calls as "denied". It also used today's call limit for actions that were only waiting for approval, so plan reviews for fee-burden shops never reached a person. I split the two: safety rules deny, team capacity pushes the action to tomorrow (most valuable shops first), and approval requests get their own daily limit.

**F5:** Running the same day again reset the daily limits, so 22 actions that should have waited for tomorrow went through on the second run. The limits were counted in memory, and a fresh start forgot them. Now the harness counts today's usage from its own records when it starts, so a re-run or a restart after a crash can't get round the limits. There's a test for it.

**F6:** Follow-ups were checked too early. A support call fixed a device 1-4 days later, but the check five days after the call looked at failures over the last seven days, mostly from before the fix. So calls that worked looked like failures (0 of 7). Now every check waits for a full week of data after the action could have worked.

**F7:** Approved actions got lost. When a person approved a field visit, the shop's daily limit had already been used up by the approval request itself, so the visit was blocked, and the next day the worker asked again. Shop S130 was approved eight days in a row and never contacted. Now approved actions skip that count, wait in line if the team is busy and run first the next morning. The worker also waits while a person is deciding.

**F8:** The same alert went out every day. The partnerships team got the same distributor alert 19 times in 30 days. Now an action isn't repeated while the last one is still waiting for its follow-up, so reminders go out once a week while the problem lasts.

**F9:** The calendar counted as success. Pensions and benefits arrive early in the month and lift every shop, so the follow-ups in early January gave actions credit for the pension rush. Now each shop is compared with how a normal shop did the same week.

**F10:** A long slowdown stopped looking like a slowdown. The area check compared the last two weeks with the four weeks before, so after about three weeks Sangrur's slowdown had become the new normal and the check stopped flagging it. The worker then blamed rival apps for single Sangrur shops, sent them reminders, and took credit when the whole district recovered. Now the area check also compares with three months ago.

**F11:** Lucky shops made the worker look good. A healthy shop with a bad week by chance got a device tip, went back to normal on its own, and the worker counted it as a success. Over 30 daily checks these chance flags add up. A rule that's 99% right on one day is still wrong for several shops in a month. See E9.

**F12:** My own test mistake. I scored day-1 detection on data the 30-day test had already extended and got 66%. Now the scoring script refuses to run on the wrong data.

**F13:** A data outage came back as a fake slowdown. Gurdaspur's data was missing for three days (18 to 20 Dec). On day 1 the worker handled it well: no shop there was contacted and the data team was told. But the missing days were counted as zero earnings, so for the next two weeks Gurdaspur looked like it was earning 25% less than usual, and the worker sent the regional team two wrong "area slowdown" notes. I found it on 23 Dec by printing one district's full story (`python -m src.story Gurdaspur`). None of the overall scores showed it. Now, days when most of a district's shops open the app but show no transactions are treated as missing, not zero, and left out of every comparison. There are tests for it.

**F14:** The free Gemini tier was unreliable on 25 Dec: HTTP 503 "high demand" errors on the fast model, and timeouts on every call to the stronger one. Nothing broke, because every AI call has a rules fallback. But it means the AI columns can quietly turn into the rules. The comparison now prints a progress line every 10 calls, stops calling a model after its first 5 calls all fail, and says in the results when the rules stood in.

**F15 (late Dec):** My messages were too general. I showed each owner one of the worker's WhatsApp messages. A and E would have replied the way it asked. B, C and D would not. B wanted to know who was writing first ("Pehle batao kaunsi company ho"), and the Rs 1,200 in the message had nothing to do with his business. C said: "'Kya kuch badla hai' likhoge to ignore, tumhe pata hona chahiye." D wanted to know how many bills it would take and how long each one takes, not just an earnings number. A said a HELP reply is only worth it if the call comes the same day, and that anything with a link or OTP is fraud.
So now every message says it is from Eko and who is writing, uses the shop's own numbers (how many withdrawals failed out of how many, last week against a usual week), names the likely problems instead of asking "has something changed?", promises a call within 24 hours, and says Eko never asks for an OTP, PIN or link. New-service offers give the number of transactions a day, the minutes each one takes and the setup cost, and offer a visit to show how it works. I haven't tested the new messages with owners yet.

**F16 (26 Dec):** The first versions of the new checks flagged healthy shops by bad luck. On one test world they looked clean. But on 8 worlds, each checked on 5 different mornings, the transfer-failure check flagged 4 healthy shops and the Sunday check 2. The cash check flagged shops that had stopped for a while, or had a device problem, in the middle of the 12 weeks. The dead-device check fired on shops that had just come back from a full stop.
The fixes: rush days are compared with the rest of the same month; only shops open on 85% of days are judged; a pattern is flagged only if it would happen by chance less than once in 100,000 checks; and a dead device only counts if the rest of the shop kept going on at least 10 of the last 14 days. After that there were no false flags in those 40 mornings, and the 30-day run didn't change. It's the same lesson as F11: a check that runs on 200 shops every day will meet bad luck often.

**F17 (26 Dec):** With Gemini reading replies, a shop with a refund problem got the wrong fix. The owner wrote that refunds for failed transactions take 5-7 days, Gemini read it as a device problem, and because the shop's own words counted as strong evidence, the worker sent a device support call. With the rules reading the same message, that shop got "unknown, ask the owner".
The fix: an AI reading now counts in full only when something in the data points the same way. If nothing does, it becomes a reason to call and ask, not to act (`src/diagnose.py`). Keyword readings work as before, so none of the normal numbers changed. I replayed Gemini's readings from that run through the new code: the refund shop now gets a call to ask, the balance shop is named correctly, and no wrong step is sent. Then I ran it for real again (17:58). Gemini read the same refund message as a device problem again, and this time the worker called to ask. In a third run (18:09) Gemini read it as a balance problem, and the worker asked again. So Gemini's reading of the same words can change from run to run, which is one more reason not to let one reading decide on its own. There are tests for it.

**F18 (26 Dec):** In that second field run, Gemini's column for the owners' quotes came out exactly the same as the rules on all 13, including answers it had got right in the first run. Almost certainly its calls were failing ("high demand" again) and the rules were standing in, but the report didn't say so. It's the same trap as F14. Now a failed reading is tried once more after a short wait, the quotes are read a few seconds apart, and the report marks every answer where the rules stood in.

**F19 (26 Dec):** The worker kept bothering shops it had already fixed. I built a page that replays the 30 days, clicked on S130, and saw it get the same offer again on the day the worker marked it as recovered. A shop that was shut for three weeks still has a low 30-day total for weeks after it is back, so it kept being flagged. In one 30-day run, 16 steps went to shops that were earning normally again. Now, if the last step worked and last week was a normal week, the worker leaves the shop alone unless something new goes wrong. It also ignores what the shop said before it recovered. There are tests for both.

**F20 (26 Dec):** The worker answered six complaints with a how-to guide. S180 had raised six device tickets in 60 days. The worker sent it a WhatsApp with steps to fix the device, and only called ten days later, because the cheapest step comes first. The shop owners I met had told me what hurts most is that nobody answers. Now a shop with two or more device tickets in 30 days gets a call straight away.

**F21 (26 Dec):** My money sum lost money and I hadn't noticed. The README said 1 extra shop kept in every 100 would bring Eko Rs 2.9 lakh a month. At my own costs, running the worker for all those shops would have cost more than Rs 50 lakh a month. The README now starts from the break-even point, about 1.7 extra shops in every 100 each month.

**F22 (26 Dec):** A false alarm in my own safety check. After a 30-day run it said shops in the district with missing data had been contacted. They had, but only after the data came back, which is right. The check now looks only at the days when the data was missing.

**F23 (26 Dec):** My favourite shop story was luck. At S147, 42 of every 100 withdrawals were failing. The worker asked support to call, saw no change ten days later, got a visit approved, and marked the visit as a success. I had picked it as the first story to show. Then I made a chart of it for my slides and saw that the failures had stopped on 28 December, three days before the visit was approved. The pretend world's answer key says the shop got it fixed by itself.
So I checked every success against the answer key, over all 8 runs. Of the 110 stopped shops that came back with the worker, 71 came back because of a step, 22 because their distributor returned after Eko's team talked to him, and 17 on their own. Of the 261 steps the worker marked as working, 55 were for shops that came back by themselves or with their distributor.
The page now says what really brought each shop back, `run_month` prints the split, and a test makes sure the stories shown first are not luck. The example is now S177, where the visit did fix the device. The worker itself is unchanged and still can't tell. With real shops nobody has an answer key, so the only way to know is a group left alone (L5, L7). A small fix for later: look at the last three days before paying for a visit. At S147 they were already clean, and the visit cost Rs 250 for nothing.

## Learnings

**L1:** Detection on our own fake data is easy, because the data and the rules were written together. 99% here doesn't mean 99% on real data. The harder and more useful tests are the diagnosis and whether the actions actually work.

**L2:** Check groups before single shops. A pattern across a district or a distributor explains many shops at once, and missing it leads to the wrong actions (see E3).

**L3:** "Unknown" is a useful answer. When the data can't tell why a shop stopped, a confident guess leads to the wrong message. Asking costs one call.

**L4:** Safety limits and capacity limits are different things. A safety limit (no consent, broken data) means never. A capacity limit (calls per day) means later, and the order matters.

**L5:** The follow-up is where an AI worker can fool itself: busy weeks, areas recovering, lucky shops. Without a comparison, it reports success it didn't cause. The check in E7 only exists in a simulation. In real life the comparison group has to do that job.

**L6:** Keyword rules look perfect on messages I wrote and fail on real-sounding ones (E8). That's the job to give the AI. But safety can't depend on one reader: money requests should be caught by the AI and the keywords, and a person should check a sample.

**L7:** The learning table still gives the worker credit for shops that came back on their own, for example after a family event. The next step is to hold back a few shops for each action, not just one comparison group overall, so each action's real effect can be measured.

**L8:** Look at single stories, not just totals. The Gurdaspur bug (F13) was invisible in every score and obvious in one district's timeline. And missing data is not zero. The same mistake would make a bank server outage look like shops slowing down.

**L9:** One simulated month is noisy (E10). Report ranges, not a single number, and size a real pilot so the difference is bigger than the noise.

**L10:** The AI and the rules are good at different jobs. The AI is much better at reading messy, mixed-language messages. The rules are better at deciding, because they say "unknown" when the data can't tell, and the AI tends to guess. When the worker acts on people's earnings, a confident wrong reason is worse than "unknown".

**L11:** The field changed what the worker looks at, not just how it talks. Cash and app balance running out never show up in a shop's total earnings, so no amount of tuning the old checks would have found them. I had to go and ask.

**L12:** Cheapest-first isn't always right. A dead device needs a person, not a WhatsApp guide, and two of the owners said they answer calls, not messages. The first step should depend on the problem and the shop. Finding more problems also costs team time: in the second test world, most of the new calls had to wait for the team's daily limit.

**L13:** Not every problem is the worker's to fix. Customers moving to UPI is a product question for Eko. The worker can't see it yet, and it shouldn't message the shop about it. It belongs in a monthly report to the product team, by area.

**L14:** Test the AI on real words, not only on messages I wrote. On my own test messages Gemini was far ahead (20 of 23 against 6). On the owners' real words it was level (8 against 9), because real messages are often about something that isn't on the list, and that is exactly where the AI guesses. So the AI's reading is evidence, and the rules decide how much it counts.

**L15:** Nobody answers. I started with "nobody notices when a shop goes quiet". The visits showed the other half: one owner left an app because nobody took his calls, and another's distributor doesn't pick up. The worker now calls a shop that has already complained. The next step is for it to check that our own teams did what it asked them to do.

**L16:** Look at it the way a user would. F19 was invisible in every score, and obvious after two minutes of clicking on shops. It's the same lesson as L8.

**L17:** Do the money sum from the cost side first. It is easy to write down what one more shop earns and forget what it costs to look after the other 99.
