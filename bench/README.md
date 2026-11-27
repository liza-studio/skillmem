# Benchmarks

`longmemeval.py` scores retrieval against **LongMemEval** (Wu et al., ICLR 2025).

The oracle file is **not vendored** — it is a third-party dataset with its own
licence, and it is 15MB. Fetch it from the upstream project and drop it here as
`longmemeval_oracle.json`:

    https://github.com/xiaowu0162/LongMemEval

Then:

    python bench/longmemeval.py

What the script does, so a number from it is read for what it is:

- Each question gets a fresh database holding only that question's own
  evidence sessions, one `document` record per turn. It measures finding the
  turn among a few sessions, not in a long history.
- Questions with no turn marked as holding the answer are skipped and counted
  (`skipped_no_support`); `evaluated` is the denominator.
- It searches with whatever the install has. Without the `semantic` extra, or
  with the model not in the cache (`skillmem doctor` downloads it), search
  carries on with BM25 alone: a log warning for a missing model, nothing for
  a missing extra or `MEM_SEMANTIC=0`, and a result either way. The report's
  `retrieval` field says what the stored turns of the evaluated questions
  allowed: `hybrid` when every one got an embedding (`turns_embedded` =
  `turns_stored`), `bm25` when none did, `mixed` otherwise (`none` when no
  question was evaluated). Check it before calling a number hybrid. Even in a
  hybrid run a single query has no vector candidates when nothing is similar
  enough, and is then ranked by BM25 alone.
- `median_seconds_per_query` is per question and includes storing (and
  embedding) that question's sessions. It is not search latency. It is taken
  over every sampled question (`sampled`: the first 100 unless `--sample`
  says otherwise), the skipped ones included, and those have no search in
  them.

## Reporting results

Report `hit@k` and MRR (what the script computes: a hit is one supporting
turn in the top k, not recall over all of them) with the retrieval mode (BM25-only / vector-only / hybrid) and
the embedding model stated, so the number can be compared against other tools'
published methodology. A bare percentage without those two facts is unfalsifiable
and should not appear in the README. State the commit the run was made on and
the denominator as well: the commit of the run behind the README's
LongMemEval table was not recorded.
