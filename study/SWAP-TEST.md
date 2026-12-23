# Does the AI already know the cheaper swaps?

Fixed before the run, 2026-12-23. 10 alloys, one session each, claude-sonnet-5-5, no tools and none of our data.

**Alloys:** random draw (seed 20261223) from the cases in `swap_check.py` that have a swap with 30%+ lower cost,
95%+ of the strength and 90%+ of the stretch. No alloy twice, or within 2 atomic % of another. At least 8 possible replacements each. At most 2 cases with the same cheapest replacement.

**Question 1, open:** name up to 5 published alloys that would be a good swap. We can score only alloys that are in the dataset
(within 2 atomic % for each element, same processing, test and structure).

**Question 2, list:** pick the best swap from up to 10 alloys in the dataset, and estimate the strength of each.
A pick is right if it meets all three limits. Compare with a random pick and with always picking the cheapest.

**Rule, on question 2:** 7 or more right of 10: the AI already knows, so stop. 4 or fewer: build the function. 5 or 6: unclear.

**Limits:** 10 alloys is small. Published strengths of the same alloy differ by about 37% between papers. The draw contains only
alloys that have a swap. Costs in the scoring come from our tool.

## Result, 2026-12-23: stop

- List question: 7 of 10 right, exactly at the stop limit. A random pick expects 1.4. Always picking the cheapest gets 5.
- The 3 misses failed on strength and cost, cost only, and stretch only.
- Strength estimates: 99, median error 27.5%. Published values for the same alloy differ by a median of 37.3% between papers.
- Open question: 45 suggestions. 36 are not in the comparable data, so we cannot score them. Of the other 9, 3 were right.
- $0.61 API-equivalent. 10 sessions, two questions each.
- Changed after a preview and before any AI run: at least 8 possible replacements, and no near-identical alloys.
