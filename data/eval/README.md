# Checker evaluation set

`claims_seed.jsonl` holds **synthetic** cases written for this repository to catch regressions.
It does not measure real accuracy. For that, label at least 300 claims from real AI answers with
two people, resolve disagreements, and pass the file with `--cases`.

One JSON object per line:

- `answer`: the AI answer
- `errors`: fact statements the answer gets wrong, or `confused:<competitor>`
- `tag`: kind of case

All cases use the fictional brand in `scripts/eval_judge.py`.
