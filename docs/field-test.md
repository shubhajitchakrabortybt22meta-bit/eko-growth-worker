# Second test world: problems from the field visits

Run on 26 Dec 2026, 19:04 with `python -m evals.check_field` (diagnosis by: rules, replies read by: gemini:gemini-3.5-flash-lite).

The first test world was written alongside the worker, so the worker partly knows its answers. In this one, some shops behave the way the owners described in the field visits (`docs/field-notes.md`). I added each problem to this world before changing the worker. Where the worker has no cause for a problem, the right answer is "unknown, ask a person", not a confident guess and the wrong fix.

The same world is run twice: once with the checks added after the field visits switched off (how the worker was before), and once as it is now.

Shops without one of these problems that the new checks flagged anyway: before, none; now, none.

## Cash runs out on rush days

From Shop A. Customers come, but the shop runs out of cash on its busiest days, so withdrawals can't rise on rush days and people go to the next town. Everything else carries on, so total earnings look fine.

| | Before | Now |
|---|---|---|
| Shops with this problem | 8 | 8 |
| Noticed by the morning check | 0 | 4 |
| Named the real cause | 0 | 4 |
| Said "unknown" and asked the owner | 0 | 0 |
| Guessed another cause | 0 (none) | 0 (none) |
| Steps that fit | none | check_in_call 4 (3 waiting for the team's daily limit) |
| Wrong fixes sent | none | none |

- S100: the worker said `cash_shortage`. Step: check_in_call (waiting for the team's daily limit).
- S155: the worker said `cash_shortage`. Step: check_in_call.
- S173: the worker said `cash_shortage`. Step: check_in_call (waiting for the team's daily limit).

## App balance runs out on Sundays

From Shop B. The shop has cash, but its app balance runs out on Sundays and holidays when banks are closed, so money transfers stop on its busiest day.

| | Before | Now |
|---|---|---|
| Shops with this problem | 6 | 6 |
| Noticed by the morning check | 0 | 4 |
| Named the real cause | 0 | 4 |
| Said "unknown" and asked the owner | 0 | 0 |
| Guessed another cause | 0 (none) | 0 (none) |
| Steps that fit | none | check_in_call 4 (3 waiting for the team's daily limit) |
| Wrong fixes sent | none | none |

- S028: the worker said `float_shortage`. Step: check_in_call (waiting for the team's daily limit). The shop had written "Sunday ko bank band, balance khatam.", read as cash_shortage (gemini:gemini-3.5-flash-lite).
- S060: the worker said `float_shortage`. Step: check_in_call.
- S133: the worker said `float_shortage`. Step: check_in_call (waiting for the team's daily limit). The shop had written "Cash zyada hai, app mein balance kam.", read as float_shortage (gemini:gemini-3.5-flash-lite).

## Failed transfers and slow refunds

From Shops A and B. Transfers fail after the customer's money is taken, refunds take days and nobody answers the phone, so the owner moves work to another app.

| | Before | Now |
|---|---|---|
| Shops with this problem | 6 | 6 |
| Noticed by the morning check | 3 | 4 |
| Named the real cause | n/a (no cause for it in the playbook) | n/a (no cause for it in the playbook) |
| Said "unknown" and asked the owner | 0 | 3 |
| Guessed another cause | 3 (competitor_incentive 2, missing_product 1) | 1 (competitor_incentive 1) |
| Steps that fit | wa_earnings_reminder 2 | check_in_call 3, wa_earnings_reminder 1, field_visit 1 |
| Wrong fixes sent | wa_product_offer 1 | none |

- S054: the worker said `unknown`. Step: check_in_call. The shop had written "Failed transaction ka refund 5-7 din mein aata hai, tab tak customer mujhse ladta hai.", read as device_problem (gemini:gemini-3.5-flash-lite).
- S055: the worker said `competitor_incentive`. Step: wa_earnings_reminder.
- S080: the worker said `unknown`. Step: check_in_call, field_visit.

## Customers moving to UPI

From Shop B. Younger customers now send money home themselves with UPI, so transfers fall slowly. A message to the shop can't fix this; it's a product question for Eko.

| | Before | Now |
|---|---|---|
| Shops with this problem | 6 | 6 |
| Noticed by the morning check | 0 | 0 |
| Named the real cause | n/a (no cause for it in the playbook) | n/a (no cause for it in the playbook) |
| Said "unknown" and asked the owner | 0 | 0 |
| Guessed another cause | 0 (none) | 0 (none) |
| Steps that fit | none | none |
| Wrong fixes sent | none | none |


## Dead device, nobody to call

From Shop C. The fingerprint device's RD service expired, the distributor moved to another company and stopped answering, and the owner didn't know whom to call. Withdrawals and bills stopped weeks ago; recharges carry on.

| | Before | Now |
|---|---|---|
| Shops with this problem | 5 | 5 |
| Noticed by the morning check | 2 | 3 |
| Named the real cause | 0 | 3 |
| Said "unknown" and asked the owner | 1 | 0 |
| Guessed another cause | 1 (competitor_incentive 1) | 0 (none) |
| Steps that fit | wa_earnings_reminder 1, check_in_call 1 | check_in_call 3 (1 waiting for the team's daily limit) |
| Wrong fixes sent | none | none |

- S124: the worker said `device_problem`. Step: check_in_call.
- S197: the worker said `device_problem`. Step: check_in_call. The shop had written "RD renew nahi hua, aur kisko bolun yahi nahi pata.", read as unknown (rules (AI failed)).
- S198: the worker said `device_problem`. Step: check_in_call (waiting for the team's daily limit).

## What the owners said, read by each reader

These are the owners' own words from the visits. None of them asked for money or credit, so the money row only counts false alarms (`docs/model-comparison.md` tests real money requests).

| | rules | gemini:gemini-3.5-flash-lite |
|---|---|---|
| Cause read correctly | 9 of 13 | 8 of 13 |
| Wants contact read correctly | 10 of 13 | 11 of 13 |
| False money alarms | 0 | 0 |
| AI failed, rules used instead | - | 0 |

- "Haan, HELP likh dunga. Par usi din call aani chahiye. Agle hafte aayi to kya fayda." (means: unknown) → rules: unknown; gemini: unknown
- "Pehle batao kaunsi company ho. HELP nahi likhunga, seedha likhunga: rate kya doge?" (means: competitor_incentive or fee_burden) → rules: unknown; gemini: competitor_incentive
- "Machine band hai, kisi ko bhejo." (means: device_problem) → rules: device_problem; gemini: device_problem
- "Nahi. 800 rupaye bill se? Kitne bill karne padenge, pehle yeh to batao." (means: missing_product or unknown) → rules: unknown; gemini: fee_burden
- "Haan, START likh dunga. Saath mein poochunga: machine kitne ki hai aur training kaun dega?" (means: missing_product) → rules: device_problem; gemini: distributor_switched
- "Customer hai, cash nahi hai. Bheed wale din 2 baje tak galla khaali ho jaata hai." (means: cash_shortage or unknown) → rules: cash_shortage; gemini: cash_shortage
- "Sunday ko bank band, balance khatam." (means: float_shortage or unknown) → rules: float_shortage; gemini: cash_shortage
- "Paisa kat gaya, pahuncha nahi. Customer dukaan pe khada rehta hai." (means: unknown) → rules: unknown; gemini: device_problem
- "Naye ladke khud phone se bhej dete hain." (means: unknown) → rules: unknown; gemini: competitor_incentive
- "Machine ka RD khatam ho gaya, distributor phone nahi uthata." (means: device_problem) → rules: distributor_switched; gemini: device_problem
- "Monthly charge le rahe the aur commission kam tha. Doosre ne zyada diya, main chala gaya." (means: competitor_incentive or fee_burden) → rules: competitor_incentive; gemini: competitor_incentive
- "Mazdoor aur buzurgon ki ungli ghisi hoti hai. Teen-chaar baar lagao, phir bhi fail ho jaata hai." (means: device_problem) → rules: unknown; gemini: device_problem
- "Koi aake machine chalu kar de aur ek baar samjha de. Phir kar lunga." (means: device_problem) → rules: device_problem; gemini: device_problem

## Where this comes from

The problems and quotes are from `docs/field-notes.md`. Why the four checks were added, and how I set their thresholds on the normal test world before counting what they caught here, is in `docs/build-log.md` (E13 and F16).
