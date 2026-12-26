# How this was built

I built this with Claude, an AI assistant. Eko's brief allows AI-assisted work, so here is a plain account of who did what.

## What the AI did
Claude wrote almost all of the Python code and the tests. It also wrote the first drafts of every document in this repo, this one included, working from my notes, my survey answers and the results of each run. While we built, it ran the tests and the simulations and found and fixed most of the bugs listed in the build log.

## What I did
- I read Eko's brief, decided to take it on and set myself the 27 December deadline.
- The first field plan only covered shops with a payment counter. I asked why, since the brief talks about micro-entrepreneurs in general. That is why two of the five visits were to businesses without a counter.
- On 23 December I asked for the whole approach to be argued from different sides, starting again from zero. That changed the plan: say openly that results on made-up data only show the loop works, build the follow-up loop first, test the AI on messages it hasn't seen, and put the shop visits first.
- I chose to build on fake data first and add the field data after the visits, so the build didn't wait for the visits.
- A friend and I did the five visits ourselves, around Kurali and Khuda Ali Sher, and filled in the answers. Those answers changed the worker: four new checks and new messages (build log E12, E13 and F15).
- I set up the project on my laptop, got the Gemini API key and kept it there, ran the rules vs Gemini comparison and put the code on GitHub.

- On 26 December I asked for a page where anyone can see what the worker does and click on a shop, instead of reading a terminal. Building it showed the worker bothering shops it had already fixed (build log F19).
- I asked for a second debate from different sides, on what was still missing. It found that my money sum lost money, and that I hadn't said the 30-day test used no AI. Both are corrected now.

## What I checked
- I ran it on my own laptop (Windows, Python 3.13): the tests, the morning check, a working day, the safety checks, the 30-day test and one shop's full story. I got the same numbers as in the README.
- The rules vs Gemini comparison ran only on my laptop, because the key never leaves it.
- I ran the second test world with Gemini reading the owners' real words. That run showed Gemini turning a refund complaint into a device problem, which led to the change in build log F17.
- I looked at single shop stories (for example `python -m src.story S177`), not only the totals.
