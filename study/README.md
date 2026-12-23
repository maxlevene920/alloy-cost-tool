# Tests

| File | Purpose |
|---|---|
| `make_tasks.py`, `tasks-60.json` | The 60 design tasks and the rule that made them. The file leaves out the cost limits. |
| `run.py`, `score.py`, `analyze.py` | Run the AI on each task, score it, and summarize |
| `sourcing_pilot.py` | China's share of metal imports |
| `swap_check.py`, `swap_pilot.py`, `SWAP-TEST.md` | Cheaper alloys of similar strength, with the rules and the result |
| `results/` | Scores from my runs |

The scripts need the trade data: run `tool/fetch_trade.py` first. New downloads can differ from the data I used, so results can change. The AI runs use your own Claude Code login.

```
../tool/.venv/bin/python -m unittest
../tool/.venv/bin/python make_tasks.py
../tool/.venv/bin/python run.py my-run without with search --tasks tasks-new.json --jobs 4
../tool/.venv/bin/python analyze.py traces/my-run
```

`results/` leaves out prices, and gives only totals for the China share test, because the details would reveal the trade data. The outside price check is not here, because those prices are private. The full AI logs are also not here, because they contain trade data.
