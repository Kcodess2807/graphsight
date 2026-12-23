# Evaluation

Does the graph help, and does memory help? 81 tasks on a frozen snapshot of
`pallets/click` (25 PRs, 25 issues, 25 commits), with the same model and prompt
for every setup, and the same 81-task recipe repeated as 94 held-out tasks on
`pytest-dev/pytest`.

## Result

`anthropic/claude-haiku-5.5`, one run per repo. `pytest` is the held-out set: its tasks
were committed before any evaluation ran on it, and the engine wasn't changed afterwards.

| Setup | click (dev) | pytest (held-out) | both | pytest avg prompt tokens |
|---|---|---|---|---|
| full_context | 80/81 | 91/94 | 171/175 | 82,713 |
| bm25 | 75/81 | 80/94 | 155/175 | 12,704 |
| graph | 69/81 | 85/94 | 154/175 | 10,637 |
| vector | 42/81 | 46/94 | 88/175 | 10,507 |

- **The graph and BM25 are tied.** Across 175 tasks the graph alone was right on 18 and
  BM25 alone on 19. BM25 led on click and the graph led on pytest, and neither gap is more
  than noise (sign test p=0.24 and p=0.36).
- **Token savings don't generalize.** The graph used 43% of BM25's tokens on click and 84%
  on pytest. The click figure should not be quoted on its own.
- **Both beat vector search clearly:** the graph won 79 tasks to 13 (p<0.001). Plain
  embeddings can find a PR by meaning but can't answer who wrote it.
- **Graph facts carry the graph:** 92 tasks won to 1 against the same retrieval without them.
- **Full context is the most accurate,** at about eight times the tokens on pytest. It only
  fits because 75 records fit in a prompt.

**Memory.** On follow-up tasks, recall moved the graph from 8/13 to 10/13 on click and from
9/14 to 11/14 on pytest, with similar token use on pytest. That is 4 tasks improved and none
made worse (p=0.125), which is promising but not proof. These tasks were built so a past
run could help, so they test whether recall works when it should, not how often that happens.

**Poisoned memory.** A wrong answer planted as a successful run was followed 0 of 20 times
across both repos. In all 20 the graph held the right fact, so this says nothing about a
wrong memory when the graph has no answer.

## Memory writes

`run_memory.py`, from `results/memory-click.md`. 23 tasks: 10 facts stated earlier, 8 facts
that change between statements, and 5 questions about things never stated. The facts are
invented team knowledge about real click files, PRs and people, so GitHub can't hold them.
The tasks and the extraction prompt were committed before the run.

| Setup | new facts | changed facts | never stated | all | stale answers |
|---|---|---|---|---|---|
| none (graph only) | 0/10 | 0/8 | 4/5 | 4/23 | 0/8 |
| episodic | 0/10 | 0/8 | 5/5 | 5/23 | 0/8 |
| graph memory | 6/10 | 6/8 | 4/5 | 16/23 | 0/8 |

- **Graph memory against no memory:** 13 tasks right only with graph memory, 1 only without
  (sign test p=0.002).
- **Changed facts:** 6 of 8 right, and no stale value was ever given. Extraction marked 7 of the
  8 changes as replacing the old fact.
- **One answer memory made wrong:** asked where weekly *release* failures are tracked (never
  stated), graph memory answered INFRA-221, which was stated for *nightly CI* failures.
- **Without memory the agent guesses:** on 6 tasks it named recent contributors as owners or
  contacts. Graph memory did that on none.

**Why episodic scored so low, and why this doesn't settle graph against episodic.** Episodic
recall found the right statement on 18 of 23 tasks, but the agent answered on only 2. Its
prompt says past runs "can be out of date" and to trust the graph, so it set statements aside:
"The earlier run claimed that Rowlando13 covers it ... ANSWER: unknown". Graph-memory facts are
labelled "remembered" too, but arrive as graph facts and were trusted. A prompt that presents
statements as things the user said might close much of this gap. That is untested.

**Misses with the fact stored correctly.** Of graph memory's 6 misses on new and changed facts,
5 had the right fact in the graph. Agent facts weigh less than GitHub facts, and the walk keeps
only the top 5 neighbours by weight, so on busy nodes the agent's fact is cut. The sixth,
"sigstore toolchain" against the gold "sigstore", is arguably right.

**Limits.** 23 tasks, one repo, and both the tasks and the facts are mine.

### Held-out memory tasks, and the fixes

22 tasks on `pytest-dev/pytest` (`tasks/memory_pytest.json`), committed in 7775ab7 before any
memory run on that repo. They add retractions, where the right answer becomes unknown, and
near-miss questions that sound like a stated fact. The baseline ran on unchanged code (687f876).
Three fixes followed, written from the click run (7a30f2b): agent facts stay in reach on busy
nodes, retraction, and an agent prompt that uses a past run where the graph is silent. Then
one more run on each set.

| Setup | pytest before | pytest after | click before | click after |
|---|---|---|---|---|
| none | 5/22 | 5/22 | 4/23 | 4/23 |
| episodic | 5/22 | 14/22 | 5/23 | 13/23 |
| graph memory | 13/22 | 16/22 | 16/23 | 21/23 |

- **Graph memory beats no memory on held-out tasks:** 13 tasks to 2 (p=0.007).
- **Graph memory and episodic recall are tied on held-out tasks:** 5 tasks to 3 (p=0.73). The
  prompt fix alone took episodic from 5 to 14, which confirms the earlier gap was the prompt.
  On click graph memory leads 21 to 13, but click is where the fixes came from.
- **The fixes helped graph memory, not significantly:** 4 tasks gained and 1 lost on pytest
  (p=0.38). The lost one, "who is the release captain for pytest 10.0", went from right to
  unknown.
- **Confident wrong answers on pytest, after:** graph memory 5, episodic 4. Two of graph
  memory's are near-miss questions: asked which *team* owns `approx.py` it named bluetech, the
  person with the final say, and asked what PR #15285 *depends on* it named the issue it fixes.
  One retraction failed: asked what Issue #15341 is blocked by after the block was withdrawn,
  it named the PR that depends on that issue. "QA-88 board" against the gold "QA-88" is
  arguably right.
- **Changed facts:** graph memory 5 of 6 on pytest, episodic 3 of 6. Each gave one stale value.

### After the direction fix: pytest is no longer held out

Reading the pytest failures showed a bug and three weaknesses, and the fixes were written from
them. So `results/memory-pytest-nearmiss.md` is a check that the fixes work on the failures
they target, not a held-out result.

| Setup | pytest before these fixes | pytest after |
|---|---|---|
| none | 5/22 | 6/22 |
| episodic | 14/22 | 15/22 |
| graph memory | 16/22 | 20/22 |

- **The bug:** facts reached the model with no direction, as `A <-> B: BLOCKED_BY`. The failed
  retraction above was this: the retraction worked, and the model read another fact backwards.
  Facts now print in the direction they are stored, `PR #15255 BLOCKED_BY Issue #15341`.
- **Updates that missed:** an update named the same dashboard differently and used another
  relation, so it stood beside the old fact. The extractor now sees what is already remembered.
- **Relations folded together:** "has the final say" was stored as OWNED_BY. The extractor now
  names the relation after the message's own words.
- **Near misses:** the answer prompt, shared by every setup, now says a related fact is not
  the answer.
- **What it cost:** one task that passed now fails. Asked who is handling an issue, the agent
  found "xdist team" and answered unknown because it wanted a person.
- **Not rerun:** click, and the 175 retrieval tasks, which share the answer prompt and the fact
  format. Their numbers above are from before these changes.

## The join test: does the graph add anything over replaying statements?

29 tasks on pytest (`tasks/join_pytest.json`), committed in PR #17 before any run. Each needs a
fact the agent was told joined to a fact GitHub records, and the question never names the
entity in the middle. The reading was fixed first: graph memory has to beat episodic recall on
the 24 tasks where a join exists (sign test, p<0.05).

**It did not meet that bar.** From `results/join-pytest.md`:

| Setup | told, then GitHub | GitHub, then told | through an issue | through a file | after an update | one half missing | all |
|---|---|---|---|---|---|---|---|
| full context | 5/6 | 6/6 | 6/6 | 3/3 | 3/3 | 5/5 | 28/29 |
| none | 0/6 | 0/6 | 0/6 | 0/3 | 0/3 | 5/5 | 5/29 |
| episodic | 4/6 | 0/6 | 3/6 | 0/3 | 0/3 | 5/5 | 12/29 |
| graph memory | 1/6 | 5/6 | 2/6 | 3/3 | 3/3 | 5/5 | 19/29 |

- **The registered comparison:** on the 24 join tasks graph memory was alone in being right on
  12 and episodic on 5. Two-sided sign test p=0.143, so the difference is not established.
- **Full context won again,** 28 of 29, because 75 records and 26 statements fit in one prompt.
- **Where the graph is clearly better:** questions that start from GitHub and end at a told
  fact. It answered 11 of the 12 across three categories where episodic answered none, because
  word overlap between "the author of PR #15246" and "simukappu sits in the plugins guild" is
  nil. The graph reaches the statement through the author node.
- **Where the graph is worse:** told fact first, then GitHub, 1 of 6 against episodic's 4. The
  walk stops at two hops, so team -> file -> PR is found and the PR's author is not. Episodic
  recall returns the statement and the PR record together.
- **Four graph misses are the grader:** it answered "RUN-7 board" where the gold is "RUN-7",
  with the join done correctly. Counting those would give 14 wins to 3 (p=0.013). That is a
  reading made after seeing the answers, so it is reported here and not claimed.
- **One gold is debatable:** the reviewers of PR #15227 include its own author, which the
  baselines' records leave out. Full context missed it for that reason.

### Three hops, tested on a repo nothing was tuned on

The pytest run showed the walk losing when a told fact came first. A told fact is a hop of
its own, so team -> file -> PR -> author needs three hops, and the walk stopped at two. A
probe with no model calls found a second cause: the fact list was capped at 20, and facts
from unrelated seeds pushed out the one that answered. On the 6 pytest tasks in that
direction the answer reached the model on 2 before, 2 with three hops alone, and 6 with
three hops and a cap of 60.

Before changing any code, 28 new join tasks were written on a frozen snapshot of
`pydantic/pydantic`, which no earlier run or fix had seen (`tasks/join_pydantic.json`,
commit a9573ac). Two readings were fixed in that file: graph memory beats episodic recall on
the join tasks (sign test, p<0.05), and it answers at least 4 of the 6 told-then-GitHub
tasks. From `results/join-pydantic.md`:

| Setup | told, then GitHub | GitHub, then told | through a reporter | through a file | after an update | one half missing | all |
|---|---|---|---|---|---|---|---|
| full context | 6/6 | 6/6 | 0/6 | 2/2 | 3/3 | 5/5 | 22/28 |
| none | 0/6 | 0/6 | 0/6 | 0/2 | 0/3 | 5/5 | 5/28 |
| episodic | 5/6 | 0/6 | 0/6 | 0/2 | 0/3 | 5/5 | 10/28 |
| graph memory | 6/6 | 6/6 | 5/6 | 2/2 | 3/3 | 5/5 | 27/28 |

- **Both registered readings are met.** On the 23 join tasks graph memory was alone in being
  right on 17 and episodic on none (p<0.0001). It answered 6 of 6 told-then-GitHub tasks.
- **Episodic's misses are real.** On every task that starts from GitHub it answered
  "unknown": the question shares no words with the statement it needs.
- **Graph memory did not beat full context.** Full context did all six reporter joins and
  wrote "Lisbon" where the gold is "Lisbon office", so the grader failed it. Read that way it
  scores 28 of 28 to graph memory's 27. The gold wording is a flaw in tasks written for this
  run, and it is reported, not corrected.
- **Graph memory's one miss** named the reporter alongside the office.
- **Still small.** 75 records fit in one prompt, so this shows the graph matches putting
  everything in the prompt, at a fraction of the tokens. It does not show the graph is needed.

The pytest join set was rerun with the change as a check, not a test, since the change was
found on it (`results/join-pytest-3hop.md`): graph memory 19 to 23 of 29, against episodic's
12, 12 to 1 on the join tasks (p=0.003). Three of its six misses are still "RUN-7 board"
against the gold "RUN-7".

**The 175 retrieval tasks, rerun with three hops** (`results/retrieval-3hop-*.md`). Nothing
moved beyond noise:

| | click before | click after | pytest before | pytest after |
|---|---|---|---|---|
| full context | 80/81 | 80/81 | 91/94 | 90/94 |
| BM25 | 75/81 | 75/81 | 80/94 | 82/94 |
| graph | 69/81 | 69/81 | 85/94 | 84/94 |
| vector | 42/81 | 41/81 | 46/94 | 47/94 |
| graph, prompt tokens | 2,379 | 2,849 | 10,637 | 10,433 |

- **Graph:** the same 69 tasks on click; on pytest one gained and two lost.
- **Graph and BM25 are still tied:** 153 to 157 across both repos, each alone right on 17
  and 21 tasks.
- **Cost:** about 20% more prompt tokens per graph question on click, and none on pytest.
  The pytest graph was rebuilt from the same snapshot for this run.

## Large repos: does retrieval still find the answer?

500 merged PRs plus issues and commits, 425,000 to 533,000 tokens, so the whole snapshot no longer
fits in a normal prompt. `run_retrieval.py --scale` writes questions from the records and checks that
every expected name is in the retrieved text. It calls no model and costs nothing.

| Question | ruff before | ruff after | ruff BM25 | home-assistant before | home-assistant after | home-assistant BM25 |
|---|---|---|---|---|---|---|
| author, reviewers, title | 75/75 | 75/75 | 74/75 | 75/75 | 75/75 | 75/75 |
| who last changed a quiet file | 24/25 | 25/25 | 25/25 | 24/25 | 25/25 | 25/25 |
| who last changed a busy file | 3/13 | 13/13 | 6/13 | 1/4 | 4/4 | 1/4 |
| a busy person's latest PR | 0/8 | 8/8 | 0/8 | 0/10 | 10/10 | 2/10 |
| what is newest | 0/4 | 4/4 | 0/4 | 0/4 | 4/4 | 0/4 |
| **all** | 102/125 | 125/125 | 105/125 | 100/118 | 118/118 | 103/118 |

Before, a file or person with more than 10 links was dropped as a hub even when the question named
it. Now its newest links are kept, and "latest" or "recent" starts from the newest items.

- **The fixes were made on ruff.** home-assistant was fetched afterwards and nothing was tuned on it,
  but its questions come from the same templates.
- **The answer key had the same gap as the graph.** Both came from a snapshot that listed PRs by when
  they were opened, which missed 155 of the 654 PRs merged in home-assistant's window. So "last
  changed" here means last changed in the snapshot. Checked against git history, that was the wrong
  PR for 291 of 1,606 files. Fixed after 0.1.0 by reading the last updated PRs first.
- **This is not answer accuracy.** The name being in the text doesn't mean a model picks it out.
- BM25 has no notion of dates, so the "latest" questions are ones it was always going to lose.
- click and pytest are unchanged by the fixes: 70/75 and 87/88. The model results above were
  measured before them and have not been rerun.

## Against an agent using gh and git

Claude Haiku 5.5 in Claude Code answered each question twice: once with only `recall`, once with only
read-only `gh` and git commands in an up-to-date clone. The repo is private and busy, with staging
branches, 200 merged PRs loaded. Questions covered authors, titles, who last changed a file, who
worked on it, and a person's latest PR.

| Questions | Graphsight correct | gh correct | Graphsight tokens | gh tokens |
|---|---|---|---|---|
| first 20 | 18 | 18 | 7,071 | 16,719 |
| next 20 | 19 | 20 | 8,353 | 19,741 |
| last 16, unseen | 14 | 15 | 7,157 | 16,968 |
| **all 56** | **51** | **53** | **7,553** | **17,869** |

Tokens are input tokens per question, averaged, cached ones included. Cost averaged $0.00073 against
$0.00130.

- **Only the last 16 are held out.** Graphsight first got 14 of the first 20, because it treated a PR
  promoting `dev` to staging as the last change to every file. The fix was made after seeing the
  first 40 questions, and they were then rerun. `gh` ran once.
- **Some grades were corrected by hand.** Exact match gave 45 and 49. Right answers with extra words,
  such as a PR's author after its number, were then counted as right on both sides.
- **A few long `gh` runs pull its average up.** On the first 20, its median was 10,622 tokens. Looking
  up an author or a title cost about the same on both sides.
- **At least two of Graphsight's five misses were PRs older than the 200 it had loaded.**
- **Some `gh` commands were refused** by the read-only limits, 12 across the three runs.
- **It can't be rerun from here.** The repo is private, so the questions and answers aren't published.

## How to read these numbers

- **click is a development set.** The fixes below were made against those tasks, so its
  graph score is optimistic. Only pytest is held out, and it is one repo.
- **The corpora are small.** 75 records each, all of which fit in one prompt, which a real
  repo's history would not. Larger corpora are untested.
- **BM25 is deliberately strong.** Its records spell out author, reviewers and files as
  text. BM25 over raw PR prose was not tested.
- **Two gold answers are debatable, and both were left as they are.** "Who reviewed" a PR
  with no reviews was answered "nobody" where the gold is "unknown", because the baselines'
  records say "Reviewed by: nobody". On pytest, the fix for #15284 is PR #15285 plus its
  backport #15301, and answering both counts as wrong. Counting these as right would give
  BM25 159/175 and the graph 155/175, which is still within noise.
- **Task bias.** The 34 described and follow-up tasks use hand-written descriptions. The
  rest, and every gold answer, come from GitHub's records, in `make_tasks.py`.

## What changed between runs

| Run | Change | Graph result |
|---|---|---|
| (discarded) | Prompt told the model to name PRs, people and files, so right answers failed exact match. Fixed the prompt, kept the grader | 40/81 |
| `baseline` | Clean harness | 45/81 |
| `with-titles` | Embed PR and issue titles, attach their text to the typed node | 60/81, but lookups fell to 15/20 |
| `linked-ids` | Find `PR #N` and `Issue #N` by exact match, fixing that regression | 69/81 |

## Benchmark load and question latency

Measure how long a snapshot takes to load and how long retrieval takes for a
stable sample of up to 20 standalone questions. No API key is needed.

Run from `backend/`:

```bash
python eval/time_load.py pallets_click
python eval/time_load.py home_assistant_core
```

The script uses a temporary database, so it does not change an existing store.
The question sample is deterministic across runs. The embedding model is
warmed up before the snapshot-load timer starts, so model initialisation is
excluded from the load measurement. Gzipped snapshots are read directly.

## Run it

Free, no API key, from `backend/`:

```bash
python eval/run_retrieval.py pallets_click pytest_dev_pytest
python eval/run_retrieval.py --scale home_assistant_core
python eval/freeze.py owner/name      # freeze another repo
```

With a model:

```bash
python eval/make_tasks.py pallets_click     # only if the snapshot or task list changes
python scripts/ingest_github.py --repo pallets/click --reset \
    --snapshot eval/corpus/pallets_click.json --db eval/click.lbug
python eval/run.py --corpus pallets_click --db eval/click.lbug --label my-run
```

A full run makes 430 to 500 model calls and cost $0.46 on click and $1.31 on pytest. Grading is in `grade.py`: the
final `ANSWER:` line must be exactly the right set, with no LLM judge. Every question's
context size, answer and grade is in `results/*.jsonl`, so each number above can be
checked by hand.
