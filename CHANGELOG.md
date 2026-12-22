# Changelog

## Unreleased

- **`init --codex` writes the memory's hooks for the Codex CLI** to
  `~/.codex/hooks.json`: the briefing at session start, recall on a prompt and
  before a shell command, a recap when a turn ends. Until now Codex had the
  MCP tools only, and used the memory when it thought to. Codex runs a new
  hook only after its owner has trusted it in `/hooks`. `uninstall` removes
  them and leaves the owner's hooks.
- **Claude Code and Codex are told where the other stopped.** A Codex
  session's recap is put together from its rollout with no model and is
  written to the notes of the folder it ran in, where Claude Code's recaps
  are; each agent is shown them at session start.
- **`init --gemini` writes the reading hooks for Gemini CLI** into
  `~/.gemini/settings.json`: the rules and the last recaps at session start,
  recall on a prompt. A Gemini session leaves no recap of its own yet.

## 0.13.1

Hardening: what the secret filter cuts and where it is applied, a recap child
that cannot outlive its hook, and an import that no longer locks other
sessions out of the database. Everything from "Four fixes from a review of
the whole 0.14 branch" down was already on this line of code, unreleased,
since 0.13.0.

- **An SQLite older than 3.51.3 can corrupt a database two processes write
  at one instant.** This is SQLite's WAL-reset bug (3.7.0 to 3.51.2, fixed in
  3.51.3, backported to 3.44.6 and 3.50.7:
  https://sqlite.org/wal.html, section 11), not skillmem's, and every earlier
  release ran on it too. On macOS it was met on every try: an import beside
  another writer ended in `database disk image is malformed` with SQLite
  3.45.1, 3.49.1 and 3.50.4, and never with 3.54.1. So on macOS with such an
  SQLite an import holds the write lock from its first write to its last, as
  0.13.0 did; everywhere else it takes the lock per file. `skillmem doctor`
  now names the SQLite it runs on and warns of one with the bug: the cure is
  a Python built with SQLite 3.51.3 or later.
- **A nested write reports the error that ended it**, not `no such
  savepoint`; and two hook events no longer share an id on Windows when the
  system has no entropy.
- **A hook the watchdog ended always says so.** The watchdog killed the
  recap's child and then went to write `watchdog after Ns`; the hook, woken
  by the child's death, wrote `model-failed rc=-9` in its place, or ended the
  process before any line was written. The line is written first now, for
  half a second at most, and the child is killed after it. `hooks-status`
  counted such runs as a failing model, or did not count them.
- **A resumed session is not briefed twice.** SessionStart's `inject` and
  `session-history` read `source` from the hook's input and print nothing on
  `resume` (logged as `skip:resume`): the conversation being resumed already
  holds what the first start put in. `startup`, `clear`, `compact`, `fork`,
  an unknown value, no field and no input at all are briefed as before;
  `mcp-guard` runs on every start.
- **Stop's recap no longer calls a model.** After a turn the hook writes a
  mechanical note from the transcript: the last requests, the files changed,
  the tools used, how the last answer began, and the request that got no
  answer, if one did. No `claude`, no slot, nothing leaves the machine, and
  the note passes the secret filter. The model is called once, at SessionEnd,
  and its recap replaces the mechanical note; with no free slot or no answer
  the mechanical note stays. A note a model wrote is never replaced by a
  mechanical one: when the session goes on after it, what was done since is
  added below the model's text, under `## AFTER THIS RECAP (mechanical)`,
  rewritten as the session goes on, and the model's next recap replaces
  both. The next session is shown the beginning of both parts, within the
  same 600 characters a note had before: below a long recap the added part
  is no longer cut off. `SKILLMEM_RECAP_STOP_MODEL=1` brings back the model on Stop, as
  through 0.13.0; a final recap that finds every slot busy then leaves the
  mechanical note, where 0.13.0 ran without a slot.
- **The secret filter cuts more.** `GITHUB_TOKEN=`, `DB_PASSWORD=`,
  `CLIENT_SECRET=` and `*_KEY=` passed it: `\b` does not fall between `_` and
  a letter. Also cut now: `Authorization:` values, `Bearer` / `Basic`
  credentials, `--password X` / `--token X`, the password in
  `scheme://user:password@host` (postgres, mysql, mongodb, redis, amqp,
  https), `github_pat_`, `gho_`, `ghs_`, `xoxb-`, `xoxp-`, `hf_`, `пароль:`,
  and a private key block cut in half (BEGIN without END, END without BEGIN).
  `tokens: 12345678`, hashes, session ids, dates and amounts are left alone.
- **The filter does not cut personal data.** E-mail addresses, phone numbers,
  card numbers, tax and registration numbers, bank accounts, amounts,
  Telegram ids and IP addresses are stored as written: a rule such as "send
  mail from info@…" is the owner's own text.
- **The filter after a review of the whole release.** A name in quotes is a
  name: `{"password": "…"}`, `'DB_PASSWORD': '…'`, `'api_key' => '…'` and
  `password := …` are cut. A name may begin with anything and is read in
  either case: `PGPASSWORD=`, `MYSQL_PWD=`, `clientSecret=`, `accessToken`,
  `SMTP_PASS=`, `aws_secret_access_key =`, `secret_key=`, `private_key:` are
  cut; `sort_key=`, `bypass=`, `tokens:`, `password_policy=` are not.
  In `token: Bearer <key>` the key is cut and the word `Bearer` stays; it
  was the other way round.
  A sentence after `password:` is not cut, in Russian or in English: after
  a bare colon, a word written as a word with the sentence going on after it
  is prose, and `Пароль: никогда — только файлом` or `password: always from
  the vault` is stored as written. **This differs from 0.13.0: a password
  made of plain words after `password:` is not caught** —
  `password: correct horse battery staple` passes, where 0.13.0 cut its first
  word. `password: hunter` with nothing after it, `password=hunter and more`,
  a quoted value and a word with a digit, a sign or mixed case in it are cut
  as before.
  A reference to where the secret is kept is not the secret:
  `client_secret: ${CLIENT_SECRET}`, `TOKEN=$GITHUB_TOKEN`,
  `os.environ["API_TOKEN"]`, `process.env.API_KEY`, `{{vault_token}}` and
  `!secret name` are left alone.
  `Authorization: token <key>` is cut when the key has a digit in it.
  A word after `Authorization:` is a sentence about the header:
  `Authorization: required for every endpoint` and
  `authorization: Optional[str]` are stored as written, and so are
  `Authorization: ${AUTH_TOKEN}`, `token: Bearer ${TOKEN}` and
  `secret: Basic overview of the plan`; a value with a digit, a sign or a
  capital inside it is cut. The word has to be the whole value:
  `Authorization: admin:Pa55w0rd` and `Authorization: abcdefgh!9` begin
  with a word and are cut, and so is `Authorization: Basic admin:Pa55w0rd`
  — after `Basic`, `Bearer` or `token` a run with a digit in it goes.
  Half a private key block takes the key's own lines and not the text
  beside it: `Never deploy on Friday` above an `-----END PRIVATE KEY-----`
  stays. It is read by the line: a line of one run of base64 is the key's
  unless it reads as a word or a number, and a word between two lines of
  the key goes with them; a key written in groups of one width is the
  key's; from a line of prose only a run of twelve characters or more next
  to the marker goes. A marker with no line of a key beside it — `The key
  starts with -----BEGIN OPENSSH PRIVATE KEY----- and lives in keys/` — is
  a sentence about keys and is stored as written.
  Blocks that are never closed are read once: 300 KB of
  `-----BEGIN PRIVATE KEY-----` or `<private>` with no closer took 12 and
  30 seconds, in 0.13.0 too.
  The measure the filter is held to, as standing tests: what 0.13.0 cut is
  cut (but the sentence after `password:`, a reference, and the word
  `Bearer` in `token: Bearer <key>`); the owner's rules are stored as
  written. The names 0.13.0 knew are read first, as it read them: a wider
  rule had taken a name for a piece of another value
  (`Authorization: password="…"`, `x_secret: a»_«TOKEN="…"`, a name of more
  than 200 characters) and left what stood after it.
  A rule about the header is stored as written inside markup:
  `**Authorization: required**`, `` `Authorization: required` ``,
  `(Authorization: required)`, `«Authorization: обязателен»`,
  `Authorization: Optional[access_token]`,
  `Authorization: Basic base64(login:password)`. The word is read by the
  character: `Authorization: x(` and 8000 dots took 0.2 s, and four times
  that for each doubling.
  Beside half a private key block, lines that read as words go only
  between two lines of the key: `Never` and `share` before its first line
  stay, the marker with them (one such line before an `END` still goes: a
  key's last line is short). Groups that are all words or capitals —
  `Only COPY`, `Call MIKE ASAP` — are not a key. A second marker inside
  what was cut brings nothing back. Of the key's lines folded into one,
  a short piece before a long one goes with it.
  After the last round of review. Headers one inside another are read
  once: `Authorization:(` 5000 times took 10 s, and four times that for
  each doubling — a value that was kept was searched again from its start;
  now only a value of 256 characters or fewer is kept. A sentence after
  `password:` goes on with a whole word of letters: `password: abcdef
  **x1**` and `password: hunterhunter [prod]` are a value with a note
  beside it and are cut, as 0.13.0 cut them. Markup that opened before the
  name may close after the first word: `**Пароль: никогда** — только
  файлом` and `_password: never_ in chat` are stored as written. A key
  after a name goes with its marker: in `secret: -----BEGIN RSA PRIVATE
  KEY-----` and the key's lines, the marker had been cut as the value and
  the lines left. In `password: token: <key>` the second name is a name
  and the key is cut. A value cut after `Authorization:` always leaves
  its mark. Filtering `name:=[secret redacted]` again keeps the `=`.
  The standing test of "what 0.13.0 cut is cut" no longer asks the code
  under test what may be left, and counts what it checked.
- **Recall cuts a long record as it did.** The mechanical note's helper had
  taken the name of the function `auto-recall` and `tool-recall` cut titles
  and bodies with: their lines came out a character shorter with `…` at the
  end, and a row with no body was an error. Unreleased; found by review.
- **SIGTERM while the recap's child is being started.** The hook's handler
  was put in place after the child was started: a signal between the two
  ended the hook and left the child running in a session of its own. The
  handler is set first, and a signal that comes during the start kills the
  child's group as soon as the child is known.
- **Records already stored are not rewritten by the wider filter.** A record
  given again word for word (its file imported again, its own text sent back)
  is compared as 0.13.0 stored it: hash and approval stay. Other text is a
  rewrite and goes through the wider filter whole; an approved record is
  still the owner's to rewrite, and a rewrite still needs approving again.
- **The recap's text is filtered three times**: the transcript window before
  it goes to `claude -p`, the note before it is written, and the notes
  `session-history` reads back into a new session (notes on disk from before
  are not rewritten; they are filtered as they are read).
- **The recap's `claude -p` child runs in its own process group** and is
  killed with everything it started on its timeout, when the watchdog ends
  the hook, and when the hook is sent SIGTERM (logged as `terminated
  (SIGTERM)`). On Windows the child alone is killed, as before.
- **The final recap keeps to `SKILLMEM_RECAP_MAX_PARALLEL`.** SessionEnd's
  recap ran when every slot was busy; many sessions closed at once each
  started a model. It waits for a slot while a call would still fit, and
  makes none without one (`skip:busy`). `skillmem recap` by hand is not held.
- **An import no longer holds the write lock for a whole directory.**
  `skillmem migrate` ran as one transaction: with thousands of files, a recap
  indexing its note beside it waited out its busy timeout (`index-failed
  OperationalError`; the note was on disk and not in the database). A file
  whose record already says what the file says is answered by a read, with no
  write lock; a new or edited file is its own transaction.
- **MCP.** `mem_learn` stores `private` by default, as storage and every other
  surface do (it said `public`). A refused near-duplicate carries a hint:
  `mem_update` the existing record first, `check_conflicts=false` second; an
  answer to a call that switched the check off says so. `mem_search` and
  `mem_recall` answer with `semantic: true|false`, and warn when nothing was
  found without the semantic layer. A new record's slug over MCP is lowercase
  latin letters and digits joined by `-`, `_` or single dots; records that
  exist keep theirs, as do imported files, the owner's own and HTTP's.
- The pending-rules file is renamed into place instead of rewritten.

- **The briefing no longer asks the agent to tell you that your pinned rules
  do not fit.** The note that names the pinned rules not given in full ended
  with "Tell the user once this session that their pinned rules no longer fit
  the briefing". On a test base of 500 rules with 46 pinned (12 fit) the agent
  did as asked: the remark was in 81 to 87 of 150 answers in each of three
  series, and of the 24 runs of tasks that wanted an answer with nothing
  added 2 to 4 passed, against 24 of 24 on a base where the pinned rules fit
  (there the whole note is absent, not the request alone).
  The note still names the rules and still tells the agent to read each
  before acting; an agent may still mention it unasked.
  - You are told by your own commands instead: `skillmem doctor` as before
    (`briefing.pinned_not_in_full` and a `warning`), and `skillmem pin`, which
    after a pin or an unpin now prints one line while some pinned rule is not
    given in full. Both count the briefing as `init` installs it, on the
    database and with the `SKILLMEM_BRIEFING_RULES` of the shell they run in.
  - What is lost: the agent is no longer asked to bring it up. Pinned rules
    stop fitting without a pin too — a pinned rule edited longer, more `user`
    records approved ahead of the rules, an import — and then you learn of
    it only by asking: `skillmem doctor`, or `skillmem pin` repeated on a
    rule already pinned, which changes nothing and prints the line.
  - Only this one request is gone. The briefing still asks the agent to tell
    you once about unapproved records and about a pinned rule replaced by one
    that is not pinned: neither was in the measurement above.

- **An index of every approved rule at the start of a session.** The briefing
  gives the text of the pinned rules; of the others the agent was told a count
  and to search. In a series of 981 runs a rule the task did not name (how an
  answer is to be written, what to do before a kind of file is edited) reached
  the agent in neither way. Now:
  - A new SessionStart hook, `skillmem hook rules-index`, prints one line for
    each approved rule, pinned or not: the record's number and its title, in
    title order, and a note that a title is not the rule. No texts, no
    unapproved records, no rule that an approved record replaces. It is a
    hook of its own because the briefing alone is near the 10,000 characters
    Claude Code lets a hook print. `skillmem init` installs it; an
    installation made before needs `skillmem init` once more.
  - An index over 9,500 characters goes in parts: `init` installs the hook
    three times (`--page 2`, `--page 3`) and each prints its part, about 680
    rules in all. Each hook of an event has its own limit of 10,000
    characters (measured on Claude Code 2.1.318). Asked instead to call a
    tool for a long index, the agent did not call it in four probe runs of
    four.
  - What three parts cannot hold is read with the new tool `mem_index`, in
    pages of 20,000 characters (`offset`); the last part says from where.
  - `mem_get` reads a record by `id`, the number in the index, as well as by
    slug.
  - `SKILLMEM_BRIEFING_RULES` has a third value, `index`, and it is the
    default. `pinned` is the briefing as it was, without the index; `all` is
    unchanged. The briefing's line about the other rules names the index
    instead of "found by search only". The variable is what the new hook
    reads; the option `--rules` of `inject` changes the briefing only.
  - The index costs tokens in every request of the session: about 40
    characters a rule. What it gives and what it costs is being measured.

- **What a hook hands over says that the owner's current message comes
  first.** One line, with the output of `auto-recall` and `tool-recall` and at
  the top of a session briefing that has records in it: "What the owner says
  in the current message outranks any memory record: where the two differ,
  do what the message says." A record is what was true when it was written;
  nothing the hooks printed said which wins. The line is outside the hooks'
  budgets and takes no record's place. It is a sentence for the model to
  read, not a mechanism: whether agents follow it is not measured yet.

- **A rule that another approved record replaces is no longer handed out.**
  In the pilot an old rule ("sums in thousands") was the first result of
  every search for it and the rule that replaced it was the fifth; nothing in
  the database said one stood for the other, and which of two similar texts
  is the newer one cannot be told from the texts. The column `supersedes_id`
  was in the schema and unused. A record now names the one it replaces:
  - `skillmem supersede NEW OLD` (`--off` takes the mark off), or `mem_update`
    with `supersedes` (a slug; null clears it). The mark is one field of the
    new record; the old record is not changed and not deleted.
  - The mark holds while the new record is live and approved. Then the old
    one is not in the session briefing (and is not counted there), is not
    shown by `auto-recall` or `tool-recall`, and comes after every other
    result in `search`, `mem_search`, `recall` and `mem_recall`, where its
    entry says `superseded_by`. `skillmem cat` and `mem_get` still read it and
    say what replaced it. Delete, archive or un-approve the new record, or
    take the mark off, and the old one is back.
  - An agent cannot use this to take a rule of yours out. The mark of a
    record you wrote or approved changes only at your terminal (INV-03). An
    agent can mark a record of its own, and that changes nothing until you
    approve the record; `skillmem trust`, `skillmem review` and the offer in
    chat show what the record says it replaces before you answer, and a mark
    that changed after you were shown the record fails the approval, as a
    changed text does. A mark that points at a deleted record is shown too
    (restored, that record would be replaced at once). `skillmem write` at a
    terminal approves the text it writes and not a mark: when it approves a
    record that was unapproved and carries one, it takes the mark off and
    says so; a record already approved keeps its mark. The offer in chat
    leaves out a proposal that an approved record already replaces.
  - The offer in chat (`pending-rules`) pins "approve" to the version it
    displayed: the hash it keeps is of the text it read to show, not of the
    listing made a moment earlier. A rule is offered there only when its
    text and title as shown, escapes included, fit (1,500 and 300
    characters); a text of control characters used to pass by its raw length
    and grow fourfold on screen. The rest go to `skillmem review`.
  - For callers of the library: `storage.set_trust` takes
    `expect_supersedes`, the `supersedes_id` the owner was shown. A call that
    does not pass it approves only a record with no mark; for a record that
    carries one it raises `MemoryConflict`.
  - A replaced record is also the last candidate of each signal before the
    pool of fifty is cut, so replaced records cannot fill the pool and keep
    the one that holds out of a search. The vector signal's floor on the
    cosine is asked before that cut.
  - The mark does not look at projects: an approved record of one project
    that names a rule of another replaces it everywhere.
  - A record cannot replace itself or a record that already replaces it,
    directly or through others. A chain is fine: every link but the last is
    out.
  - `export-all` writes `supersedes: <slug>` (null when there is none), and
    `import-vault` restores it for a dump that has the key, after every file
    is in; a dump made before 0.14 leaves the mark as it is. Every mark that
    changes is taken off before any is set, so a dump that turns a pair
    around restores whatever the order of its files, and a mark that cannot
    be set leaves the record the one it had. `supersedes: null` clears a
    mark that points at a deleted record too. Approval does not
    travel with a dump, so a restored mark holds once the new record is
    approved again. A dump naming a record that is not there lists that file
    as failed, saying the record itself was imported and its mark was not.
    As with `pinned`, a dump you import is taken at its word: a file edited
    to carry `supersedes` marks a record of yours when you import it.
  - Not done: nothing marks a pair by itself. Two rules about the same thing
    with no mark are both handed out, each with its date, as before.

- **`auto-recall` stays silent on a weak match.** It showed what the search
  ranked first, whatever that was: exactly five records in 126 of 144 runs of
  a pilot, since the ranking (RRF) has an order and no measure of how good
  its first place is. A record the ranking picked is now shown only when it
  is close to the prompt by one of two measures, and nothing ranked lower
  takes the place of one left out:
  - the cosine of the prompt and the record is at least
    `SKILLMEM_AUTO_RECALL_MIN_COSINE` (default 0.51), or
  - the record holds at least `SKILLMEM_AUTO_RECALL_MIN_WORDS` of the
    prompt's distinct words, stems of three letters and more (default 0.20).

  Either one set to 0 switches the test off. A value that is not a number
  from 0 to 1 is the default.
  - Where the defaults come from: the pilot's synthetic database (107 rules,
    42 skills, short Russian texts) and 56 prompts written for this, each
    with the records relevant to it, labelled before any score was computed.
    0.51 is the cosine with the best F1 over the records the hook showed for
    half of the prompts. Alone it left out 16 of the 34 relevant records, and
    the model does not see jargon ("deploy only through deploy_gated.sh" is
    at 0.11 from a prompt that asks how to deploy a hotfix), so the share of
    words was added: 0.20 is the largest share that keeps 13 of the 14
    relevant records of the same half. With both, over the 56 prompts, the
    hook shows 110 records instead of 278, 31 of the 34 relevant ones among
    them (79 of the 110 are still not relevant), five records at once for 3
    prompts instead of 54, and nothing for 12 of the 27 prompts that have
    nothing relevant in memory (before: for none). The second measure was
    added after both halves had been looked at, so the other half is not an
    independent check of these numbers.
  - What it costs. A relevant record that is far by both measures is no
    longer shown: 3 of 34 on that database, and more where the texts are
    jargon or the prompt is long (the share of words falls with the length
    of the prompt). The suite pins one such case with the real model: a
    skill titled "Рестарт бота…" is not shown for a prompt that says
    "рестартовать бота", which the stemmer does not join. The agent can
    still find it by searching; the briefing tells it to.
  - Each call's line in the hook log carries `min_cosine`, `min_words`, the
    closest cosine among the records the search picked (`best`) and how many
    of them were left out (`weak`): what to choose other values by.
  - Without the embedding model (`MEM_SEMANTIC=0`, no `fastembed`, no model
    in the cache) there is no cosine and the hook shows what ranks first, as
    before; the log line says `relevance: off:no-embedding` and has no `best`
    or `weak`. A record with no embedding is not judged, and neither is one
    whose text changed between the search and the measure. `tool-recall` is
    unchanged: its test is the words of the call.
  - The measure is one more read of the records picked (five at most) and
    one more run of the embedding model on the prompt, which the search
    already runs once for each of its four queries.
  - For callers of the library: `storage.closeness(conn, query, slugs)` is
    the measure, and `recall_skills` now returns each skill's `content_hash`
    (`skillmem recall --format json` shows it; `mem_recall` does not).

- **The session briefing gives the text of pinned rules only.** Two series of
  24 tasks on one database of 107 rules. With every recent rule's text in the
  briefing (the entry below) the rule one task needed arrived, and so did 36
  rules no task had asked for; the agent applied two of them out of place
  (a line about refunds in a cash report, a rule about letters to the bank in
  the notes of a meeting), and the score did not move. Memory helped where it
  found what a task needed and failed on rules that must hold whatever the
  task is; which rules those are is the owner's to say.
  - `skillmem inject` gives a `feedback` record only when it is pinned
    (`skillmem pin <slug>`, `mem_pin`): its text and the day it last changed,
    most recently changed first, while `--budget` lasts. A rule that is not
    pinned is not listed, by text or by title; one line says how many more
    approved rules are in memory and that a search finds them.
  - A pinned rule that does not fit is not dropped in silence: the briefing
    names the pinned rules it does not give in full and tells the agent to
    read each before acting, and `skillmem doctor` has a `briefing` section
    (`pinned_rules`, `pinned_in_full`,
    `pinned_not_in_full`, `rules_by_search`, a `warning` when something is
    cut), with `--rules all` as well. When the list of names is cut short the
    briefing points at `doctor`, which has every one. `doctor` computes it as
    `inject` does,
    with the arguments `init` installs and its own environment; a hook
    edited by hand to another `--budget` or `--types`, or a
    `SKILLMEM_BRIEFING_RULES` set only for Claude Code, may differ.
  - The whole briefing stays under what a hook may print. The records
    stopped at 8,000 characters and each note around them was bounded, but
    every note at once came to 10,466 on a database made for it, and Claude
    Code would have shown a preview. Past 9,700 the records give way to the
    notes, which say what is missing and where to read it.
  - `--rules all`, or `SKILLMEM_BRIEFING_RULES=all` for a hook already
    installed, gives every approved rule as the entry below describes. The
    option wins over the variable; a value that is neither `pinned` nor `all`
    is the default.
  - **This changes what an upgraded install hands over.** A database with no
    pinned rule gets a briefing with no rule in it and the line that counts
    them: before 0.14 it was 30 titles. Pin what must always arrive. Only the
    owner changes the pin of an approved rule (it is their record), so this
    is done in a terminal, not by the agent.
  - A pin now decides what is in every briefing, so approval does not carry
    one over. An agent can pin a record of its own while it is unapproved;
    when you approve a rule (`trust`, `review`, the offer in chat, or
    `skillmem write` over it at a terminal) a pin put before is taken off,
    and the command says so. Pin it yourself after. Skills keep their pins:
    a pinned skill is in no briefing.
  - A pinned rule that is replaced (see `supersede` below) by a rule that is
    not pinned would leave the briefing without either. The briefing names
    such pairs and `doctor` warns (`pinned_replaced_by_unpinned`): pin the
    new rule if it must hold in every task.
  - In the JSON: `rules` (the mode), `rules_by_search`, `pinned_rules`,
    `pinned_cut` and `pinned_replaced`; a pinned rule with nothing in the
    briefing is not counted in `omitted`.

- **With `--rules all` the session briefing carries every approved rule with
  its text.** Not the default: see the entry above. A pilot of
  24 tasks found approved rules that no hook gave the agent in any run: the
  briefing was 30 titles a kind, the newest by `updated_at`, whatever the
  budget (all 107 rules' titles would have taken 6,601 of its 8,000
  characters), and it did not say that 77 more existed. A title also left out
  what the rule asked for when that was in its body.
  - `skillmem inject --rules all` prints a `feedback` record with its text: pinned records
    first, then the most recently changed, while `--budget` lasts. Each rule
    is decided in its turn: its text if that fits in what is left, else its
    title, else it is counted (`omitted`), and the briefing tells the agent to
    search for what was left out and to read a rule listed by title before
    acting on it. A rule past 8 KB (its body is kept in a file) is always a
    title. `user` records are listed by title, 30 at most, as before; the
    ones past 30 are counted now.
  - For rules the cut is the budget. `--per-kind` is 0 by default and limits
    every kind when given; what it cuts is counted as omitted. An explicit
    `--per-kind 0` used to print no record at all; it is the default now.
  - Each rule's line carries the day the record last changed, and the
    briefing says that of two rules about the same thing the later one holds.
    Which rules are about the same thing is left to the reader: nothing in
    the database links a rule to the one it replaced. The day is `updated_at`,
    which a change of tags moves as well as a change of text.
  - The `md` and `text` formats stop at 8,000 characters of records whatever
    `--budget` says: Claude Code (measured on 2.1.318) replaces a hook's
    output over 10,000 characters with a 2 KB preview and a file path. The
    The limit is in characters, not bytes (9,541 characters of Cyrillic
    arrived whole); characters outside the basic plane were not measured. The
    list of rules awaiting re-approval names what fits in 600 characters.
    `--format json` keeps the budget it is given.
  - What this does not do: with more rules than 8,000 characters hold, the
    rest still arrive only when a search finds them. On the pilot's database
    40 of 107 rules fit; on a database of long rules it is a handful, where
    30 titles used to be listed. Pin the rules that must always arrive.
  - In the JSON a listed rule has `updated`, `body` when its text is given
    and `more` when a title stands for a text; `budget_tokens` is the budget
    applied.
  - A title of several lines is printed on one, a kind named twice in
    `--types` is printed once, and a rule whose stored text is not UTF-8 is
    listed by title. The order is taken without the texts, and a text is
    read only when its length is within what is left of the budget.

- **An approved rule shown by `auto-recall` or `tool-recall` carries its
  date.** The line was slug, title and text; it is now
  `- [slug] (2026-11-10) title`, the day the record last changed. A skill's
  line and a line inside the untrusted frame are unchanged. Each hook's budget
  grows by the dates it can hold (39 characters for `auto-recall`, 26 for
  `tool-recall`), so the date costs no record.

- **Four fixes from a review of the whole 0.14 branch.**
  - A recap note whose index write was refused waits in a queue in the state
    directory, and the next successful recap of any session indexes it. The
    queue is one per state directory, not per database: with two databases
    (`SKILLMEM_DB` per project) a recap for one took the other's note in. The
    marker now names the database the note was for, and a recap for another
    database leaves it alone. A marker written before this names none and is
    taken as this database's. The marker of a database no recap runs for any
    more stays in the queue; `skillmem migrate` on the note indexes it by hand.
  - tool-recall read `echo "$(git push)"`, `OUT="$(docker compose up)"` and
    `` "`git push`" `` as text in quotes and searched for nothing. What double
    quotes substitute is a command that runs, and its words are searched like
    any other command's. Single quotes and `\$(` substitute nothing, as in
    the shell, and the text of a here-document inside it
    (`git commit -m "$(cat <<'EOF' … EOF)"`) is not searched. A substitution
    in front of a command (`OUT=$(docker compose up) make build`) is matched
    apart from that command; the two used to be matched as one.
  - `test-witness` took `pytest "--collect-only"`, `pytest --collect-only=yes`
    and `cargo test "--no-run"` for test runs: the option was compared with
    its quotes on. They witness nothing now; `pytest -k "not --help"` is
    still a run.
  - A hook whose watchdog thread could not be started (`can't start new
    thread`) ended with a traceback and exit 1. It runs now, guarded by the
    alarm alone where there is one.

- **README says what `verify` checks, what leaves the machine, and where each
  number comes from.** Three claims said more than the code does. No behaviour
  of the package changed; one benchmark script reports more.
  - `verify`. The README promised that it "detects any after-the-fact
    tampering". It walks the history rows that are still there and checks
    that each chains to the one before, and that the body files of live
    records match their recorded hash. A row edited, or removed from the start
    or the middle, is reported. The newest rows cut off the end, the whole
    history deleted, rows forged onto the end, a chain rewritten with
    recomputed hashes and a record's current text changed in place (a body
    kept in the database) all pass:
    there is no key and nothing is kept outside the database. The README now
    says exactly that, in a table (*What `verify` checks*), and so does
    `skillmem verify --help` (which also says that `--strict` exits non-zero
    on a body mismatch, as it did). A clean result prints `OK: the history
    rows present chain, body files match`; it was `OK: chain intact, bodies
    match`. The check itself is unchanged; noticing a cut-off end is not
    built.
  - "No cloud". True of storing and searching. Not true of the session recap:
    the `session-recap` hook, on by default, and the `skillmem recap` command
    send the last 50 KB (20 KB at session end) of the text of the session's
    user and assistant messages to a model through the `claude` CLI, nothing
    redacted. The README says so next to each such claim and in the hook
    table, with the hook's switch (`SKILLMEM_NO_RECAP=1`, which does not cover
    the command) and when nothing is sent; `skillmem recap --help` and
    `init --help` say it too. The Claude Code plugin's description said
    "nothing leaves the machine"; it names the recap now. "Offline" mentions
    the one-time model download. `init --hooks minimal` (or `none`) after a
    full install leaves the installed hooks in place, the recap included; the
    README says so. The hook table no longer says the recap's child runs with
    no hooks whatever the CLI: that needs a CLI with `--settings` and a
    settings file that could be written. And having no tools is no longer
    called a guarantee that the summariser ignores an instruction in the
    transcript: it limits what the instruction can do. The recap's rate
    limit is said to hold only while its stamp file can be written.
  - Measurements in the README. Each states its revision, search mode,
    denominator and conditions, and says "not recorded" where that is the
    case, which is often:
    - the LongMemEval table (hit@5 0.871, 479 questions) was published with
      0.9.0 (commit `5dbb70c`) and has not been updated since; the commit of
      the run and the mode it actually ran in were not recorded, and no later
      run of the table is. Its 0.76 s is per question and includes storing that
      question's sessions. The current code was not run for this entry;
    - the 0.889 that 0.13.0 reported as "unchanged" by the recap weighting
      could not have been changed by it: the benchmark stores `document`
      records and the weighting touches `note` and `session` only;
    - 0/10 vs 10/10 and 0/30 vs 28/30: the control arm ran without skillmem,
      without a `CLAUDE.md` and with Claude Code's own memory off, and in
      the second test with file access blocked (how is not recorded). The
      numbers show
      that a stored fact reaches a new session; they are not a comparison
      with another way of remembering. Scenarios, questions, database, raw
      results, model and grading are not in the repository; `bench/ab/` is a
      different harness;
    - 18 → 26/30 is reported on the queries the weight was tried on.

    The line "Retrieval quality is measured, not asserted" is gone.
    `bench/ab/README.md` says the same of its own figures, and
    `bench/README.md` asks for `hit@k`, which the script computes, not
    `recall@k`. Not gone over:
    numbers in released entries of this file, such as 0.13.0's 1.45 s → 0.2 s
    for tool-recall, which has no sample size, machine or method recorded.
  - `bench/longmemeval.py` reports what the stored turns allowed
    (`retrieval`: `hybrid` when every turn of the evaluated questions got an
    embedding, `bm25` when none did, `mixed` otherwise, `none` when no
    question was evaluated; `turns_stored`,
    `turns_embedded`, `embedding_model`). Search carries on with BM25 when the model does not
    load, so a number could be published as hybrid without being one. It
    also says what its time covers (`seconds_cover`): every sampled question,
    storing included, skipped questions too.
  - The strength bullet at the top no longer says strength rises "only" on
    outside evidence: that holds over MCP, and the CLI, HTTP API and library
    take the caller's word, as the table below it already said.
  - The plugin listing said hooks on five events; there are six.

  No numbers were re-measured for this entry, and no comparison with other
  memory tools was added.

- **tool-recall stays silent unless the call matches.** The whole command (or
  path) was the query and the search is an OR of its words: every directory on
  the way to a file, every flag and every `cd` was a term, one shared word was
  a match, and a record could come back after every prompt of a session. On
  one owner's database (252 feedback rows and skills the hook may show) all 60
  of 60 made-up everyday calls matched something, a median of 80 records
  each; with this change 32 of the same 60 do, a median of 4. Now:
  - a Bash call is searched by the names of its commands and their plain
    arguments. Directories, options, redirections, `VAR=value`, numbers,
    hashes, comments, here-documents, names with a glob in them, quoted
    text (several words, or an option's value: a message, a pattern, a
    script) and the shell's own words (`cd`, `ls`, `cat`, `grep`, `sudo`,
    ...) are left out; a quoted path or URL still gives its file name or
    host, and a command line quoted for `ssh` or `sh -c` is read as a
    command, and so is a `$(...)`, apart from the command it stands in.
    What has a slash but does not start as a path (`deployment/shop-api`,
    `feature/x`, `org/image:tag`) keeps its last part. A name with a dot in it (`hooks.py`, `api.example.org`,
    `.env`) and a few known without one (`Dockerfile`, `Makefile`) are kept
    whole. `Edit`, `Write` and `NotebookEdit` are searched by the file's
    name, without its directories; the kind of operation is added to the
    ranking query only;
  - a record is shown when it holds one of the call's file names whole
    (`hooks.py`, not `hooks.py.bak`; in its title, body or tags), or
    at least `SKILLMEM_TOOL_RECALL_MIN_MATCH` (a share, default 0.6) of the
    words of one of its commands, `a && b` being two, and never fewer than
    two of them. A word matches as itself (by stem), not as a prefix: `git`
    is not `github`. So a command that is one word (`docker ps`, an edited
    `bin/deploy`) recalls nothing, and neither does a call with no terms
    left (`skip:no-useful-terms`). `0` asks for any
    one word. **The default is a first, cautious value, not fitted to labelled
    calls yet**; expect it to change;
  - one record is offered by tool-recall until recall of either kind has
    shown it `SKILLMEM_TOOL_RECALL_SESSION_LIMIT` times in the session
    (default 2, at least 1; auto-recall's showings count; auto-recall itself
    is not limited). The count is kept by session id in the state directory
    (`shown/`), so a session resumed under the same id continues it (Claude
    Code 2.1.318 keeps the id for `--resume` and `--continue` in print mode;
    other ways to resume were not checked). A count not added to for seven
    days is deleted with the other session ledgers, and tool calls that run
    at the same moment can each show a record once more: the limit is a
    brake, not a guarantee. Within one prompt's turn a record is still shown
    once, as before.
  The event in `hooks.log` carries the numbers (words, file names, best share,
  records that matched, records held back by the limit), not the command.
  Not done: two-letter commands (`rm`, `gh`) are not terms; an option's value
  given as a separate word is taken for an argument (after `sudo -u` too);
  `ssh host cmd args` without quotes is one command with `ssh`; a quote
  inside a `"$(...)"` ends the quoted text early; a file named by one letter
  (`a.py`) is not looked for; a command with one long
  argument (`git push origin feature-with-five-words`) asks a record for
  most of those words; a here-document's body
  and a redirection's target are not read even when they are the point.

- **Session recap: time that fits each event, a child with no hooks, a stable
  title.** The hook cut the model's time to 35 s whatever
  `SKILLMEM_RECAP_TIMEOUT` said, and one 50 s watchdog covered both `Stop`
  (which Claude Code gives 95 s) and `SessionEnd` (60 s). Eight calls with the
  hook's own flags and model on one machine took 34-55 s for Stop's 50 KB of
  transcript and 22-30 s for SessionEnd's 20 KB, so about half the Stop
  recaps there would have timed out. Now each event has its own budget:
  `SKILLMEM_RECAP_TIMEOUT` (default 85) for Stop and the new
  `SKILLMEM_RECAP_TIMEOUT_FINAL` (default 45) for SessionEnd, each acting up
  to what the hook can afford: the answer is needed 75 s after a Stop hook
  starts and 40 s after a SessionEnd one, which leaves 15 s for the note's
  lock, the write and the index before the hook's watchdog (90 s and 55 s),
  5 s before Claude Code's own limit. So inside the hook a value above 75
  (Stop) or 40 (SessionEnd) changes nothing, the defaults included, and the
  two limits are not configurable: they are the timeouts `init` and the
  plugin install, and a `settings.json` with other timeouts is not read.
  Time the hook spent waiting for a lock comes out of the model's share, a
  retry gets what is left of the same deadline (none with under 3 s left),
  and with under 5 s left at the start the model is not called
  (`timeout before the model call`). The index waits for
  a busy database only as long as the watchdog leaves. `skillmem recap` by
  hand is not held to any of this.
  The summariser's `claude -p` is started with `disableAllHooks` (checked on
  Claude Code 2.1.318: four hook events without it, none with it), next to
  the flags that take its tools and MCP servers away; a CLI without
  `--settings` gets the recap without that flag (`no-hooks-unsupported` in
  the event). Either way no skillmem hook does anything in that child any
  more (no recall, no database, no line in `hooks.log`), so its runs are not
  counted with the owner's. The note's title is `Session recap <date>
  (<session>)`, the same for every rewrite; it used to be the first line of
  the model's answer, whatever that was. A refused index write now names the
  step and SQLite's error, not just the exception:
  `index-failed DatabaseError SQLITE_CORRUPT_VTAB phase=import`. The note
  stays on disk with a marker in the state directory (`recap-unindexed/`,
  put there before the note is written, so a hook killed between the write
  and the index leaves it too), and it is indexed, without a model call, by the session's next
  `session-recap` run of any outcome (a rate-limited Stop included) or after
  any session's next successful recap; until one of those, `skillmem migrate`
  does it by hand. An unknown optional flag is dropped alone, so a CLI
  without `--no-session-persistence` still runs without hooks.

- **`hooks-status` counts by status, not by words in a line.** It called a
  hook failed when its log line contained `timeout`, `failed` or `error`, so a
  recalled slug such as `skill-retry-on-timeout` was a failure; a recap timeout
  wrote two lines and was two failures; a hook that left early or crashed wrote
  none. Every invocation now writes one JSON line to `hooks.log` when it ends:
  an id, the hook, the Claude Code event (`Stop` and `SessionEnd` are told
  apart), the session, a status (`ok`, `empty`, `skip`, `failed`), the reason
  and the duration. A crash and the hook's own watchdog are `failed` events.
  The report, text and JSON, starts with the window it counted over (first and
  last event, number of events, how much of the log was read). Lines from an
  older version are shown as line counts only: they have no status and are not
  one per invocation. The log is no longer TSV; a script that parsed it reads
  JSON lines now. A recall whose search itself failed is `failed`, not an
  empty result; a recap with no `claude` on PATH is `failed`, not a skip.
  `inject` and `skillmem recap` (event `Manual`) write events too. Appends and
  the log's rotation share a lock, so a rotation does not drop a line another
  hook wrote meanwhile, unless that hook waited 50 ms for the lock and went
  ahead without it; the count of dedup ledgers reads the files recall writes.
  Still no line: a hook killed from outside (Claude Code's own timeout), a
  hook run with no `HOME`, and a watchdog firing while the line is being
  written. `skillmem recap` reports a timeout as a timeout, not
  as `model-failed rc=-1`.

- **auto-recall leaves Claude Code's own messages alone.** A finished
  background command and a subagent's report reach `UserPromptSubmit` as a
  `<task-notification>` block: each was searched like a question from the
  owner, reset the session's dedup ledger and withdrew the rules
  `pending-rules` had just offered. The recap's `claude -p` child submits the
  recap instructions, and got memory recalled into the summariser's context.
  A prompt that is nothing but task notifications is now skipped before any
  of that (`skip:service-message` in `hooks.log`), and so is the whole recap
  prompt inside the recap's child (marked `SKILLMEM_RECAP_CHILD=1`). A prompt with the
  owner's words before, after or between pasted notifications is the owner's
  and works as before; so is the recap text pasted into a session.
  `pending-rules` keeps an unanswered offer through the turn a notification
  starts: every Stop until the owner speaks shows it again, in full, with
  anything that turn saved, and "approve" covers what the last Stop
  displayed (a second Stop in one turn repeats it too). Shapes taken from Claude Code 2.1.318 (`completed` notifications
  only), which escapes `<` in a subagent's report; the payload has no flag
  for them, so a message the owner pastes that is only such a block is
  skipped too, and a CLI that does not escape gets the old behaviour for a
  report quoting the tags. `verify-gate` still reads these messages.

- **`test_passed` over MCP has to be witnessed.** `mem_reinforce` took it on the
  agent's word. A new PostToolUse hook on Bash, `test-witness`, records when a
  test runner run alone succeeded; without one in the last 10 minutes the call
  is recorded as `self_report`, strength stays put and the response has a
  `warning`. Run `skillmem init --claude-code` again to get the hook: without
  it (and on other MCP clients) `test_passed` never raises strength. CLI,
  library and HTTP callers are unchanged.

- **One test run confirms one skill, once, in the session that ran it; the
  agent's word for a diff or for the owner raises nothing over MCP.** The
  witness above was a time stamp beside the database: for ten minutes after
  one green run every `mem_reinforce(test_passed)` counted, for any skill,
  from any session on that database, as often as it was called. Now:
  - the hook records each run with the tool call's id and the session id
    Claude Code hands it; the MCP server takes only runs of its own session
    (`CLAUDE_CODE_SESSION_ID`, which Claude Code 2.1.318 sets for a stdio
    server). A run the harness gave no session (Claude Code always gives
    one) backs any server on that database, and one it gave no id gets an
    id of its own, so the same event delivered twice without an id is two
    runs; a server that was told no session cannot take a session's run,
    so on a Claude Code that does not set the variable `test_passed` raises
    nothing. Not checked: whether the variable follows `/clear` or `/resume`
    inside a running interactive session;
  - a run is spent in the transaction that moves the strength (new table
    `evidence_used`, created on open; no schema version change): a second
    call, a parallel one, another skill or a restarted server gets
    `self_report`. Two skills confirmed by one test run take two runs;
  - a run older than the skill's last change (its text or its metadata)
    does not confirm it, since it tested something else: saving or editing a
    skill and then reporting the run that preceded it is a `self_report`.
    Both times are kept to the second, and a run in the second of the change
    counts;
  - hooks write the witness file one at a time (a lock file beside it, waited
    for one second at most: a hook that cannot have it records no run), keep
    the runs still inside the ten minutes and drop expired ones. An id seen
    again keeps its first time. The file is readable by its owner only (one
    left by the earlier hook is replaced), only a regular file is read or
    appended to, and `uninstall --purge-db` removes it with the database;
  - `diff_accepted` and `user_confirmed` over MCP are recorded as
    `self_report`: nothing on that surface can tell them from the agent's
    opinion. The owner records them with `skillmem reinforce <slug>
    --evidence user_confirmed`. In the library, `runs=` back `test_passed`
    only;
  - whatever is not backed keeps the `self_report` behaviour (recency and
    `access_count` move, strength and `confirmed_count` do not) and the
    response's `warning` says which of these it was. A backed call returns
    the run as `evidence_id`.
  The CLI, the library and the HTTP API are still not checked: they take all
  three kinds on the caller's word and count every call (`S.reinforce` takes
  the runs as `runs=`; without them it is the old behaviour). An agent with a
  shell can still fake a run, or call the CLI. Restart running MCP servers
  after the update: one started from the code before this change reads only
  the witness file's date and still counts a run any number of times.

## 0.13.0

Rules an agent saves for you now get approved, instead of sitting unapproved
for weeks — and recall finds your curated notes under a pile of session recaps.

- **Approve in chat.** A new Stop hook, `pending-rules`, asks the person (as a
  `systemMessage`, in Russian and English) about every `user`/`feedback` rule
  the last turn saved, at most three, in full, read from the database. If their
  very next message is just `одобряю` / `approve`, the UserPromptSubmit hook
  approves exactly that text (`trusted_by='owner-prompt'`) and keeps the word
  from the agent. Any other reply withdraws the offer. Longer rules are left for
  `review`. A second owner signal, documented with its limits in INVARIANTS §0.
- `pending-rules` imports the auto-memory `.md` files the turn changed, so a
  rule reaches the database (and recall) before the session ends instead of on
  a manual `skillmem migrate`.
- **`skillmem review`** walks every unapproved `user`/`feedback` memory
  (`--types` for more), shows it in full like `trust`, and asks y / n / q.
  Owner-only. The session briefing now asks the agent to tell the user about it.
- **Recall ranking.** Session recaps (`note`/`session`, ~90% of a long-lived
  database) get half their RRF score: they retell every topic and pushed the one
  curated note that answered to #28. Own 30-question set hit@3 18 → 26/30;
  LongMemEval hit@5 unchanged (0.889).
- **tool-recall** runs lexical-only: loading the embedder cost ~1.2 s on every
  Bash/Edit/Write call (1.45 s → 0.2 s).
- `init --claude-code` adds the Stop hook and deny rules for `review`, running
  hooks from Bash, and `owner_prompt`.

## 0.12.1

Packaging only; no change in behaviour.

- The plugin ships an Agent Skill, `skills/skillmem/SKILL.md`: when to recall,
  learn and reinforce, the nine tools, and the trust model.
- `.claude-plugin/plugin.json` no longer names `hooks/hooks.json`, which Claude
  Code loads from its default location anyway; the same five hooks load.
- `.claude-plugin/marketplace.json` has a description, which
  `claude plugin validate` warned was missing.

## 0.12.0

A correctness release. Several things that used to succeed quietly are now
refused or reported, so read "Before you upgrade" first.

### Before you upgrade

- **Owner-only commands need you at a terminal.** `trust` and `--untrust`,
  `rm`, `skills-archive` (both ways), `skills-restore`, `skills rm`,
  `import-vault` and `uninstall --purge-db` refuse without a TTY. MCP, HTTP
  and pack imports never count as the owner, even in your terminal.
- **Sealed records (written or approved by you) are yours.** An agent cannot
  change their text or metadata, pin or unpin them, restore them from the
  archive or revive them after you deleted them; the refusal says to write a
  proposal under a new slug. Failure reports, the nightly sweep and `decay`
  no longer weaken or stale a sealed rule.
- **Re-run `skillmem init --claude-code`** for the new deny rules
  (`skills-restore`, `--purge-db`, `--db`, and `$`, backticks or `eval` next
  to `skillmem`). They match substrings, so they also refuse your own
  commands through Claude Code that mention them in a `skillmem` directory.
- **Approval covers the kind as well as the text.** A write that changes only
  the kind drops approval unless you make it at a terminal.
- **Writing over an archived record is refused** ("restore it first")
  instead of succeeding invisibly; a pack update over one is reported skipped.
- **Imports change only the fields their file states.** `migrate`,
  `import-vault` and `skills add` no longer clear fields a file does not
  mention. `--kind`, the `note` fallback and a subfolder's project apply to
  new records only, and neither default decides an existing record's origin
  any more: a re-imported session note stays `derived` instead of becoming
  your sealed `owner` record, and a feedback rule is no longer relabelled
  `derived`. Case and whitespace variants such as `Note` also stay
  `derived` in both importers, instead of becoming `agent` or a sealed
  `owner` note (INV-14). `import-vault` restores a file as a whole skillmem dump
  only when it carries `exported_at` as well as `metadata.node_type: memory`.
  A Claude Code auto-memory has only the marker, so it is imported as a note.
  It used to reset the fields it does not state (visibility, tags, topics,
  project, TTL, strength) and raise an agent's record to `origin: owner`.
  Skipping auto-memories (the library's `import_vault` default and
  `--skip-frontmatter-memories`) no longer skips every dump too, which
  restored nothing and exited 0 (INV-06).
- **Imports refuse values they used to coerce, and exit 1 if any file
  failed** (`migrate`, `import-vault`, `skills add`,
  `init --migrate-existing`): `ttl_days: tomorrow` or `7.0`, `strength: null`,
  `visibility: ""`, `project: yes`, a mapping as `tags`, a null inside a list
  (`tags: [ops, null]`, which the library refuses), frontmatter or a
  `metadata` key that is not a mapping (`metadata: feedback` became a note,
  never a rule). The other files are still imported.
- **`migrate` reads links the way `import-vault` does:** a link leading out
  of its directory, nowhere, or to a directory is reported (exit 1) instead
  of read or passed over. So is a subfolder, which `migrate` does not
  search; its notes were left out with exit 0. Both import a note once however many links name
  it, in whatever case or Unicode form (INV-08, INV-11).
- **A folder an importer cannot read is reported:** `import-vault`,
  `migrate` and `skills add` name it "cannot be read; not imported" and exit
  1, where they passed over it and exited 0. An unreadable `SKILL.md` is
  reported skipped instead of aborting the pack (INV-08).
  Auto-discovery also reports an unreadable `~/.claude/projects` or an
  inaccessible parent through the import failure reports: `migrate` and
  `init --migrate-existing` exit 1 instead of treating it as no memories.
- **Unresolved vault attachments fail the note:** unreadable, missing,
  unsupported or out-of-vault body embeds are reported with exit 1, just
  like unresolved frontmatter attachments, instead of silently disappearing
  from the import and its backup. An explicit `attachments` list still
  overrides body embeds (INV-08, INV-14).
- **`write` at a terminal approves only a kind you name:** over a record an
  agent created, without `--kind`, it no longer approves the agent's kind;
  `trust` shows it and approves both (INV-01).
- **MCP and HTTP clear a field the same way:** a present key names the
  field and `null` clears it. An empty or null kind or visibility is refused
  everywhere, and HTTP no longer coerces types (`ttl_days: true`).
- `skillmem write --agent` without a TTY is refused on an existing record;
  `--limit` below 1 is refused.
- **Export directories have one owner.** A second database exporting into
  another's directory is refused instead of overwriting its backup. A
  database rebuilt from its dump after the original was lost is refused until
  you run `skillmem export-all <dir>` yourself once.
- **A copied database file** (`cp`, SQLite backup) copies the document bodies
  it shares with the original when first opened, and refuses to open if it
  cannot (read-only copy, missing body).
- **Scheduled jobs** for a database other than the default are named per
  database (see Known issues). Concurrent cron installs and removals now
  share a user-wide lock, preserving other databases' jobs even with
  different `SKILLMEM_HOME` settings (INV-12).
- **A GitHub token is tied to one repository.** A token file from 0.11 is
  sent nowhere: store it again with `skillmem token set --repo OWNER/NAME`.
- Opening an old database repairs out-of-range strength and TTL and invalid
  kinds (`how/to` becomes `how-to`), and stores an empty project, author or
  session (`write --project ""` in 0.11.3) as none, the one a backup restores.
- The recall hooks' "already shown" ledger has a new format; the old one is
  ignored, so an open session may see a rule once more.
- Library: `MemoryItem.confidence` and `supersedes_id` are removed.

### What is now guaranteed

[`docs/INVARIANTS.md`](docs/INVARIANTS.md) states sixteen invariants, which
function enforces each, and their status at this release (section 6);
`tests/properties/` checks them with hypothesis and real concurrent writers.
A release needs zero P1/P2 findings in three classes (section 7):

- **data**: no record, field, history row, body file or backup is lost,
  overwritten or silently not written; export → `import-vault` → export
  gives the same bytes.
- **trust**: only the owner at a terminal approves or seals; a sealed record
  changes only by the owner; unapproved titles and bodies reach a model only
  inside the frame, and an excerpt is never served as the verified text.
- **concurrency**: every read-then-write decision is made inside the write's
  transaction or by compare-and-swap.

### Fixes

- The session-recap debounce holds when the stamp reads a few milliseconds
  ahead of the clock, as a just-written file can on Windows; it let a
  second recap (and model call) through.
- Python 3.11–3.13 and Windows: `migrate`, `init --migrate-existing`,
  `import-vault` and `skills add` report a folder they may list but not
  search instead of stopping with a `PermissionError` (before 3.14,
  `Path.is_dir()` raised there) (INV-08). On Windows, `inject` writes `\n`,
  not `\r\n`; an attachment is stored as `assets/ab/….png`, not
  `assets\ab\….png`, so it round-trips; `import-vault` names a failed file
  `a/b.md` as on every other OS; an export recognises its own dump that a
  checkout converted to `\r\n`; a command closes its database when it ends,
  and the HTTP server when each request ends (it kept one connection per
  worker thread open for its lifetime), so a process that runs them (a test
  runner, a tool) can delete the file; and
  `uninstall --purge-db` deletes the database before its body files and stops
  with a message while another process holds the database open, where its
  records were left without their text (INV-06, INV-10, INV-11).
- Export preserves a complete earlier backup when a concurrent same-text
  repair restores a missing body file after export captured its excerpt,
  including when a case twin changes the dump filename (INV-06).
- Session-history and transcript discovery match names with Unicode
  normalization and casefolding, so `SESSION-*.MD` and `*.JSONL` are found
  consistently across filesystems (INV-11).
- A record renamed to a case or Unicode-normalisation variant of its slug
  (`Foo` deleted, `foo` written) is dumped under its new spelling on APFS
  and NTFS too; the old spelling stayed on disk, listed in no manifest, so
  a case-sensitive copy of the backup kept a stale file no export pruned
  (INV-11).
- A backup restored over a record rewritten since with the same text under
  another kind gives the record its dump's body: a note is no longer left
  stored as a 4 KB excerpt beside a body file. Whether a body goes in a file
  now depends only on its kind and length, and the first open by this
  release (schema v12) moves each body an earlier version placed otherwise
  (INV-06).
- Trust: `upsert` decides every refusal on the row it reads under the write
  lock. On Windows the CLI took `< NUL` for a terminal and stored agent
  writes approved and sealed. `trust` escapes control and invisible
  characters in what it shows, and pins the kind too. New text hashes encode
  title and body unambiguously; old hashes still verify. Opening a database
  that repairs a stored kind (`Feedback` to `feedback`) drops that record's
  approval: an approved note had become an approved, injected rule.
- Frame: a copy of the closing marker is escaped after any Unicode line
  break, with angle-bracket look-alikes (`⨠` and `⪥` count as the two
  brackets they show; `⊁` DOES NOT SUCCEED is one), invisible characters or control sequences. Search output, listings, history and an unapproved record's
  links are framed, and so is a pack's licence line in the `skills add`
  report. A record's links are the words of its stored text:
  `<private>` text inside a `[[link]]` outlived the scrub and was served
  unframed once you approved the record, and a pack update kept the links
  of the text it replaced. Recall applies the per-kind limit after separating
  approved from unapproved rows, so agent records cannot crowd out a rule.
- Reads: search, recall and listings re-check the caller's filter on the row
  they return; `cat`, `mem_get` and `/get` read one snapshot. A missing or
  damaged document body is served as its excerpt with a notice, everywhere.
  MCP tool failures carry `isError: true`.
- Writes: a text edit keeps every field the caller did not name. `learn`
  refuses a slug holding another kind on every surface. `write --body-file`
  and stdin keep CRLF. A database from before schema v5 upgrades instead of
  failing with "database disk image is malformed".
  Interrupted transactions and nested savepoints roll back before propagating
  Ctrl-C, exit or cancellation; reusing the connection no longer acknowledges
  later writes that disappear when it closes (INV-08). A COMMIT that fails or
  is interrupted rolls back too; it left the write lock held the same way.
  A failed or interrupted nested RELEASE also rolls back its scope's writes
  and history, preserving the outer transaction (INV-08).
- Imports: names match case-insensitively on every system, the exact
  spelling first. Attachment and pack lookups share export's Unicode
  normalization and casefolding, so aliases such as `Σ.png` / `ς.png`
  keep their assets in the imported record and backup (INV-11).
  A pack's oversized skills, slug collisions, non-UTF-8 files
  and links out of the pack are reported skipped. A skill whose own folder
  is named `build`, `test`, `dist` or the like is imported, not left out
  unreported.
- Backups: dumps, attachments, the manifest, token files and scheduler files
  are written to a scratch name and renamed. A restore brings back the
  record's times, attachments, session and a cleared deadline. Slugs that
  differ only in case or Unicode normalisation, or are too long for a file
  name, get distinct files. Canonical filename comparisons also protect
  another database's backups and keep pruning from deleting a new dump.
  Body-file GC uses the same comparison, preserving a live document after
  its filename changes Unicode normalisation or case (INV-11).
  An interrupted export's files stay listed as its own. Your export over a
  pre-0.12 manifest takes over only the files that hold your records;
  another database's and unreadable ones stay reserved, not pruned. A lost body or
  damaged attachment no longer replaces an intact backup, and neither does
  an export that finds the write lock busy: it fails instead. A slug made of
  dots gets a file name the restore reads. A restore fails a dump whose
  `owner_seal`, `origin` or `lifecycle` is not a valid value, instead of
  sealing on `'false'` or restoring `Archived` as active. A dump without
  `metadata.type`, `metadata.origin`, `originSessionId` or `strength` keeps
  the record's own value: `--kind` relabelled a stored rule as a document,
  and a missing origin made an agent's record the owner's and sealed it
  (INV-14). That holds when the record's text changed after the backup too:
  the restore put back the old text labelled `owner`, and a pack skill so
  restored was no longer removed with its pack. A library `upsert` that
  changes the text without naming `origin` keeps the row's, and an origin
  it does not name no longer seals the record. Each database's
  weekly export has its own directory (`backups/vault-<tag>` beside the
  default database's `backups/vault`). `uninstall --purge-db` deletes only
  its own body files, never a pre-0.11 file a copy's original still serves.
  A byte copy of a database (`cp`) is another database even at a moved
  original's old path: its export no longer takes over and prunes the
  original's backup, and its GC no longer deletes the original's body files.
  A database moved to another file system counts as a copy: its first
  export into its old directory asks for you at a terminal.
  `uninstall --purge-db` with no database at the default path, or at a
  `--db` path, no longer takes the empty file it opens for the pre-0.12
  database that was there and deletes a moved one's body files. A restore
  committed while an export runs no longer makes the export take another
  database's dump of that record for its own and prune it: the records it
  dumps and the ones it calls its own are one read. An export refuses to publish an
  attachment over a different file another database's export lists, and a
  record's dump never takes an attachment's name (a record of kind `assets`
  replaced `assets/X.md` on macOS and Windows). An export into a directory
  where another database dumped a record under one of its slugs is refused,
  whatever the kind folder: a restore of the directory put that record over
  yours (INV-12). One database file is one database however its path is
  spelled: on macOS `--db M.db` and `m.db` got two namespaces, so the body
  files were copied as a copy's, and a lost one kept the other spelling from
  opening at all. A token file's empty agent name is refused (its own
  records answered 404).
- Concurrency: schema migrations run in one transaction; the HTTP and MCP
  servers check permission and write in one; recap locks are OS locks the
  kernel releases when a holder dies, and a Stop recap reads the rate-limit
  stamp again once it holds its session's lock (two Stops made two model
  calls within the limit); `init` and `uninstall` patch configs by
  compare-and-swap; embeddings are computed after the write lock is released.
  A Ctrl-C while a write waits for another process's lock no longer leaves
  the transaction open, where a library or REPL caller's later writes were
  acknowledged and lost when the connection closed (INV-08).
- Hooks: every hook and `inject` runs inside one fail-open boundary (bad
  input, a broken database, a bad `--db`: exit 0 within the timeout). Hooks
  load the embedding model from cache only; a session's "already shown"
  list lives in the private state directory only, never the shared temp
  directory, where anyone could pre-create it and hide a rule; `auto-recall` reads the first
  2,000 characters of a prompt; the briefing is UTF-8 on every platform. The
  plugin installs the `SessionEnd` recap. `skillmem recap` exits non-zero
  with the reason when it wrote no recap (no `claude` on the PATH, a failed
  model call, a refused index write, a short transcript); it said "recap run"
  and exited 0 (INV-08).
- Setup: `migrate` without `--source` imports every
  `~/.claude/projects/*/memory`; with no terminal it imports nothing and now
  exits non-zero (it exited 0 with a warning, INV-08). `--db X init
  --claude-code` wires the hooks to the database its MCP entry names (they
  wrote recaps into the default one and recalled nothing from X, INV-12);
  a later `init` repoints them rather than doubling them. Cron and systemd entries survive a space,
  `%` or `$` in the data directory. A relative `SKILLMEM_DB` or
  `SKILLMEM_HOME` is made absolute where it is read, so a scheduled job,
  which runs from another directory, backs up the database it was installed
  for (it exported a new, empty one). `upgrade` sends a stored GitHub token
  across a redirect only to the same scheme, host and port.

### Platform and CI

CI runs the whole suite, property tests and hook fuzzing included, on Linux,
macOS and Windows with Python 3.11–3.13, plus a semantic-search job, a build
and a Docker check that the image lists nine tools with stdin held open. The
PyPI release reruns all of it on the tag. `scripts/release-gate.sh` requires
each new test to fail on the commit before its fix.

### Known issues

- The deny rules and the TTY check are not a wall against an agent with a
  shell: `script -qec "skillmem tr''ust x" /dev/null` passes both (INV-02).
- `inject` calls a note `import-vault` sealed "rewritten since you
  approved" it (INV-01).
- A strength an agent lowered before you sealed a record carries into your
  rewrite (INV-03).
- `find_conflicts` also matches archived rows (INV-04).
- A library `import_vault` with no terminal restores a dump's `origin: owner`
  for a kind that is not a note, without the seal (INV-02). Likewise a library
  `upsert` with no terminal stores a caller's `origin="owner"` on a new row,
  unsealed and unapproved (INV-02).
- An SQLite error that ends the whole transaction during one file's savepoint
  in `import-vault` rolls back the files imported before it and commits the
  ones after (INV-08).
- An editor save between the patcher's last check and its rename is lost,
  and so is one of two `skillmem` config patches that run at the same moment.
  Processes opening a brand-new database at the same moment can fail with
  "database is locked" (the switch to WAL does not wait); the database is
  not damaged, and a retry opens it (INV-05).
- Two clients writing the same new slug at once over MCP can get a
  near-duplicate refusal naming the other's, identical, record; `trust` can
  report "no memory" after sealing a record your other terminal removed in
  that instant; `mem_update`'s `history_entries` can count a concurrent edit
  (INV-04, INV-05).
- A restore renames a library-written attachment whose name is not its hash,
  and fails a dump whose attachment is `.txt` or has no extension; an
  attachment lost from both the store and the earlier backup is left out of
  an export without a warning (`verify` does not check attachments), and the
  restore then fails that file;
  a numeric tag from a pre-0.12 library write comes back as a string, and a
  `true` or `null` one fails its record's restore (INV-06).
- Slugs, kind, project, tags, topics, author and session are shown unframed
  (INV-07).
- A slug keeps surrounding whitespace, so `write --slug "x "` makes a record
  `cat x` cannot find. After a restore gives a pack skill another author,
  re-installing the pack refuses it. A CLI write that times out on the lock
  prints a traceback. `migrate` and packs normalise line endings (INV-08).
- `skills rm` skips a pack skill you approved without saying so; the count
  it prints is right (INV-08).
- A hook whose stdout reader has gone exits 120 with a `BrokenPipeError`,
  and one serving records whose body files are missing writes a stderr line
  per record (INV-10).
- A non-default database scheduled with 0.11 keeps its old jobs until
  `skillmem schedule remove` runs against the default database (INV-12).
  External crontab editors do not take skillmem's advisory lock; avoid
  editing the crontab while installing or removing its jobs (INV-05).
- `cat --history` does not show old text; restoring a deleted, archived
  record appends two history rows (INV-13).
- The library `upsert` stores `freshness_until="next week"`, and a float or
  string `created_at`, `updated_at`, counter or recency time, which no
  restore accepts; a note's `ttl_days: "1_0"` is stored as 10 (INV-14).
- MCP accepts a
  visibility such as `" Public "` or `Shared` that HTTP refuses (INV-14).
- Rotating `hooks.log` can lose a line another hook appends during the
  rotation (INV-16).
- The "already shown" ledger is not locked: pruning old session ledgers
  unlinks one after a `stat()`, so a line appended in between is lost and
  the rule is injected again, and `tool-recall` reads, decides and appends
  it unlocked, so parallel PreToolUse hooks can inject the same rule twice
  (INV-05).
- Windows: a `SKILLMEM_VERIFY_PATTERN` that backtracks catastrophically is
  not cut off by skillmem's own watchdog (there is no SIGALRM, and the regex
  holds the interpreter lock the watchdog thread needs); Claude Code's hook
  timeout, 10 s in the shipped wiring, ends it. `uninstall --purge-db`
  refuses while the MCP server (it keeps the database open for its session)
  or an HTTP request in progress has the database open: stop it and run it
  again (INV-10).

## 0.11.3

- Fix recall budget composition emitting the same record twice and dropping
  another. Plan sections before emitting them, account for separators, and keep
  the plan with at least as many records as a plain in-order fill.
- Remove the Docker stdin shim: it waited for EOF before starting the MCP server,
  so clients keeping stdin open never received an initialization response.

## 0.11.2

- The container holds stdin open while the server starts. A scanner that writes
  its requests and closes stdin at once raced the MCP SDK's own 0.4s import: the
  reader did not exist yet when EOF landed, only the first request was answered,
  and a catalogue listing showed zero tools for a server that has nine. Measured
  in the image, cold start, three runs each: without the shim one run answered
  and two did not; with it, three out of three. That claim shipped with a sentence saying ordinary
  clients never took this path; they did, because the shim WAS the
  entrypoint, and 0.11.3 removes it.

- Recall could hand back the rules and throw away the answer. The hook composer
  filled its character budget section by section in order: three feedback rows
  at 400 body chars fill a 1500-char budget, so the skills section no longer fit
  and was dropped WHOLE — header, rows and all. Measured on a four-month corpus,
  this was the default, not an edge case: 63% of everything injected over six
  days was feedback, and skills reached the prompt only when the feedback rows
  happened to be short. Asked what must be set before running pytest in a second
  checkout, the hook returned two generic rules and no skill — while `skillmem
  recall` ranks the skill that answers it first. Retrieval was never the
  problem; the composer discarded what retrieval found. Each non-empty section
  now reserves an equal share of the budget before the sections compete for the
  remainder, so a lone section still gets all of it and neither can starve the
  other.

## 0.11.1

- **Windows: the owner signal was fooled by the null device.** `isatty()` is true
  for any character device there, NUL included, so an agent running the CLI with
  `stdin=DEVNULL` looked like a person at a keyboard and reached every owner-only
  command. The console is now asked directly (`GetConsoleMode`), which fails on
  NUL, a pipe and a file alike. POSIX behaviour is unchanged.

- Every tool description rewritten to the same shape: what it does, whether it
  writes and what the side effect is, what the parameters mean beyond the
  schema, what it returns, and which sibling tool to use instead and when.
  Where a description promised more than the code delivered, the code was
  brought up to it: `mem_reinforce` now refuses a record that is not a skill
  (strength and decay are a skill's mechanics) and `mem_recall` caps `limit` at
  50 as it always said. Nine tools, unchanged.
- **Retiring a record is the owner's, at a terminal.** `skillmem skills-archive
  <slug>` (with `--restore`) takes a record out of search, recall, list and the
  session briefing while keeping its text, history and approval, readable by
  slug. There is deliberately no tool for it: ten review rounds established that
  an agent able to hide a record leaves the owner no trace of it, and every gate
  we built around that was one call away from open. `skills-lifecycle` lists
  what is currently hidden.
- A new `owner_seal` column, set when the owner writes or approves a record and
  never cleared, protects those records from the paths that could hide or delete
  them without anyone asking: the nightly lifecycle sweep, a pack removal, a
  delete, and any change of a record's `kind` (the briefing selects by kind).
  `origin` and `trusted_at` both move under an agent's own writes, so neither
  could carry the rule. Existing databases gain the column and its backfill on
  first open, whatever their schema version; the backfill records completion in
  `meta` and never repeats. Row-level presence used to be the proof, so a row an
  agent legitimately wrote with `origin='owner'` and `owner_seal=0` (no terminal,
  so `upsert` did not mint) was retroactively sealed on the next open. The seal
  is minted in `upsert` alone now, in both branches — insert and same-text — and
  each asks `owner_present()` for itself: a file an agent can write reaches both
  paths, so `origin='owner'` alone is not enough to mint.
- **One owner signal instead of a caller's word for it.** `owner_present()` — a
  TTY — is shared by every surface, because an agent runs `skillmem write`
  through Bash as easily as a person types it. It is accident protection, not a
  wall: a pseudo-terminal is one `pty.fork()` away, and the wall is the
  permission deny rule `init --claude-code` installs for these commands. `skillmem trust` now prints the
  record and asks before approving, pinned to the hash it displayed — an agent
  rewrite between reading a rule and approving it used to become approved text,
  and the hooks then injected the agent's version as the owner's own.
- Every mutation that touches lifecycle, approval, pinning, strength or deletion
  reads and writes inside one transaction, and carries `deleted_at IS NULL`:
  `set_trust`, `set_pinned`, `reinforce`, `decay_stale`, `sweep_lifecycle`,
  `remove_pack`, `soft_delete`, `set_archived` and the same-text metadata write.
  Each was a read followed by a write with a gap an approval could land in.
  Archiving and deleting a sealed record both default to refusing.
- `mem_recall` never fails on its own bookkeeping and waits at most 150 ms for
  it. Recording recency takes a write lock, and behind a writer that turned a
  read the hooks run on every prompt into "database is locked" — and then, once
  it stopped failing, into a ten-second wait on the default busy timeout.
- A `kind` the caller never named is not written. The guard deliberately exempts
  an omitted kind, but the write applied the default anyway, which relabelled a
  sealed record out of the briefing by another route.
- `skillmem trust` refuses a record that is archived: the nightly sweep can retire
  one between the owner reading it and approving it, and approving something out
  of every read is not what they meant.
- The owner check lives inside `set_archived` and `soft_delete`, which ask the
  owner signal themselves. Eleven callers had to remember to pass a flag and the
  eleventh did not, which is why the finding curve went up rather than down. The
  `allow_sealed` parameter is gone from both — a caller-supplied "trust me, this
  is the owner" was one round-12 P1, and the mutation asks `owner_present()`
  directly now.
- Reviving a soft-deleted sealed record needs a person at the terminal.
  `import-vault` used to set `revive=_is_auto_memory(meta)` unconditionally, so a
  forged `.md` file with `metadata.node_type: memory` matching an owner-deleted
  slug brought the record back with agent-supplied title and body — the seal
  survives delete, so the resurrected row read as an owner-approved rule to
  every caller. The refusal is inside `upsert`, where every revive path passes.
- `skillmem rm` and `skillmem import-vault` refuse without a terminal at the
  CLI layer too. Storage refuses a sealed record on its own; the CLI-level gate
  matches the accident protection `skillmem trust` and `skills-archive` already
  had, so an agent invoking these verbs through Bash gets the same "no TTY"
  answer as the other two owner commands.
- The deny rules `init --claude-code` installs also match `python -m skillmem.cli
  <verb>` — a supported entry point that shows up as `skillmem.cli <verb>` on the
  command line, not `skillmem <verb>`, so the bare `*skillmem <verb>*` globs
  missed it. Four new `*skillmem.cli <verb>*` rules cover the four owner
  commands.
- `import-vault` archives nothing without a person at the terminal, and cannot
  mint a seal. Checking the seal was not enough: an import can CREATE the row, so
  a forged `.md` landed a new record already hidden from every read, and a forged
  seal made an agent's own record undecayable and undeletable for good.
- `export-all` marks a body it could only read as an excerpt. `truncated` used to
  mean "the file is missing" alone, so a body that failed its hash check was
  written out as a whole document — and restoring that dump made the excerpt the
  record's real text, dropping the rest of an approved rule from an unattended
  weekly backup. The importer refuses a dump marked that way.
- `skillmem init --claude-code` denies every owner-only command, not just `trust`:
  `skills-archive`, `rm` and `import-vault` reached the same outcomes, and the TTY
  check in each is accident protection rather than a wall. The four verbs are
  denied wherever they land in the command line, not only as a starting prefix — a
  wrap like `script -qec 'skillmem trust x' /dev/null` reads to Claude Code as
  `script...`, not `skillmem...`, and any pty-providing helper (script, unbuffer,
  expect, socat, a python one-liner spawning through pty) reached the same paths.
  The same rules also refuse any invocation that hides the verb behind shell
  substitution: `$V`, `${V}`, `$(…)`, backticks, or `eval` next to `skillmem`.
  `V=trust script -qec 'skillmem $V foo' /dev/null` ran `skillmem trust foo` after
  the shell rewrote `$V`, and Claude Code's fnmatch saw no `skillmem trust`
  substring anywhere.
- An owner rewriting a record through a terminal keeps the approval the CLI
  minted. `_upsert_update_tx` used to clear `trusted_at`/`trusted_by`
  unconditionally on a text change, so the owner's own rule filed itself under
  `awaiting_reapproval` and dropped out of the session briefing until a separate
  `skillmem trust` ran. The write through a terminal IS the approval, so the
  three signals — owner origin, a TTY, and a caller-supplied stamp — carry the
  approval onto the row. An agent overwrite (any of the three missing) still
  resets it: approval belongs to the text that was approved. The same-text
  branch had the mirror hole — the seal was applied but the caller's stamp was
  silently dropped — and now applies both.
- Deleting twice reports the second call as nothing done, instead of appending
  another history row for the same record.
- `import-vault` restores a dump's archived state only with a person at the
  terminal. An agent can write a `.md` carrying `lifecycle: archived` and run the
  import, which is hiding a record by another route; without a terminal the
  record stays visible and the report names it.
- `skillmem trust` refuses a record whose text can only be shown as an excerpt —
  a missing body file, or one that does not match the approved hash. Approving on
  the strength of an excerpt approves text the terminal never displayed. A body
  file with no recorded hash counts as a mismatch, and a tampered file is never
  recorded as the previous version in the history chain.
- An update that touches no row raises instead of reporting success: a record
  deleted between the read and the write used to be acknowledged as stored.
- The HTTP layer answers 403 for a refusal on the owner's own record, rather than
  500.
- One imported file is all-or-nothing. A refusal partway through left the row
  written and its lifecycle, pin and counters unapplied.
- HTTP recall no longer answers 500 when its recency bookkeeping meets a write
  lock, the same fix the MCP path already had.
- An externalised body is checked against the hash of the text that was
  approved, on every read and in `skillmem verify`. The file is
  content-addressed and the row carries the hash, but nothing compared them: one
  file write changed approved words with `trusted_at`, `content_hash`,
  `updated_at` and the history chain all left intact. A body that does not match
  is not served to a model at all; the stored excerpt is served instead.
- `mem_learn` refuses a slug that holds a note **without writing anything**; the
  kind check used to run after the write, so a refused call still landed its
  tags. The conflict message for an existing slug names no parameter at all —
  `force=True` was in no surface's vocabulary and `reason=` is in neither tool
  that raises it.
- A dump carries `lifecycle` and `owner_seal`, so neither an archived record nor
  a sealed one comes back unprotected after an export/import round trip, and an
  import no longer resets a faded record's strength and recency.
- `scripts/mcp_smoke.py` runs anywhere: it seeds what it asserts through the
  server's own stdio, finds the binary through `SKILLMEM_MCP_BIN` or PATH, sends
  the server's stderr to a file (the embedding model's download progress used to
  fill the pipe and stall the server), enforces its deadline with a timer, and
  deletes its own records.

## 0.11.0

Two independent reviewers (one on the Claude side, one on the GPT side) read the
whole codebase for the first time, then re-read every fix, forty rounds deep,
each round hunting for what the previous round's fixes broke. The first pass
found its P1s not in the recap hook everyone had been staring at but in the
parts nobody had reviewed end to end: the HTTP server, body files, packs.

**Trust boundary**
- `skillmem trust` and `--untrust` refuse to run without a terminal, and
  `init --claude-code` adds `"Bash(skillmem trust*)"` to `permissions.deny`.
  Both are safeguards against an agent running the command, not an owner
  authentication: a process with write access to the database can still set
  the columns. README says which is which.
- Unapproved memory is framed by one renderer wherever a body, snippet or
  history entry reaches a model — MCP `mem_get`/`mem_search`/`mem_recall`,
  HTTP `/get`/`/search`/`/recall`, CLI `recall` (text and JSON), hooks — with
  the title (and a history entry's old title) **inside the frame**; a previous
  version is framed whatever the current one's approval — approval belongs to
  the words that were approved. Listings (`mem_list`, `/list`) carry `origin`
  and a `trusted` flag with raw titles. `mem_get` no longer returns a raw body next
  to a `trust_warning` key.
- HTTP `/write` on an existing slug demands the same permission `/update`
  does: resubmitting a public rule's exact text as private used to reassign
  its author and visibility and keep the owner's approval. `/learn` requires
  `write_public` for public skills. A soft-deleted slug is not free for anyone.
- CLI `write`/`learn` from a process without a TTY record `origin=agent`, not
  `owner`; HTTP writes record `origin=agent` instead of `unknown`; auto-memory
  imports default to `agent`.
- Pack import never overwrites a row that is not that pack's own; SKILL.md
  symlinks and files outside the pack are ignored; `git clone --`; aggregate
  caps (500 files / 4 MB); a removed pack reinstalls. Vault attachments must
  resolve inside the vault.

**Data integrity**
- Body files written from now on are `<slug>__<hash>[-<db>]+<content32>.md`:
  namespaced per file-backed database (two databases under one home no longer
  share a newly written file) and content-addressed with 128 bits (a new body
  is a new file, so publish-before-commit is safe and an outer rollback cannot
  leave a row pointing at someone else's text). Pre-0.11 files are not renamed
  and stay shared if two databases referenced one. Orphans in a database's own
  namespace are collected on the nightly `decay` run and HTTP `/decay`, under
  the database write lock, with a 60 s grace; a non-lock SQLite error there
  now propagates instead of reading as "nothing to do".
- `kind` is validated on write — `[a-z0-9_-][a-z0-9_ -]{0,31}` after
  lower-casing, trimming and collapsing whitespace — and existing rows are
  normalised once on the next open (a write) — case, runs of space, tab,
  CR, LF, VT, FF and NBSP; a pre-0.11 `visibility` is lower-cased and space-trimmed, and one
  outside `public`/`shared`/`private` becomes `private`, so old rows stay
  updatable. Filters are
  case-insensitive; a filter nothing can match returns nothing. Export refuses
  any path outside its destination (`kind="../../x"` used to write there).
- Export keeps a per-database manifest and prunes the files it wrote last
  time. Use **one destination per database**: two databases exporting the
  same `kind/slug` into one directory overwrite each other, and the first
  0.11 export over a pre-release manifest adopts and prunes that whole list.
  Strength, pin and the access/confirmed/failure counters are written to
  frontmatter now, and a body is written verbatim, so a dump→restore keeps
  exact slugs (`a_b` and `a-b` no longer merge), LF bodies byte for byte (so
  re-importing over an identical approved row keeps its approval — approval
  itself never travels in a dump), counters, pins (when the dump records
  them) and a recorded `origin` — `unknown` included. Importing a plain
  Obsidian note keeps what the row earned.
- A same-text write through HTTP, MCP or the CLI applies only the metadata the
  caller actually sent (library callers such as pack and vault imports keep
  their file-is-authoritative behaviour — a migrated file still sets kind and
  visibility; same-text provenance changes only when restoration is
  explicitly enabled, i.e. a skillmem dump or a file carrying `strength:`): a
  retried `mem_write` without a `kind` no longer turns a trusted skill into a
  note, a same-text `mem_learn` no longer flips a private skill public, and an
  explicit `topics: []` really revokes a shared audience (the lexical index
  follows). A write onto a soft-deleted slug is refused on every channel (it
  used to say OK and stay invisible); a dump restore or a pack reinstall
  revives it. An ordinary update keeps the strength the row earned (only a
  restore — a skillmem dump, or a file carrying `strength:` — sets it); `restem` indexes full
  document bodies; `reinforce` is one relative UPDATE (concurrent confirmations
  no longer lose each other). Known: `reinforce` is **not idempotent** — a
  retried call counts as new evidence; evidence ids are a later release.
- Decay: a fresh skill is measured from its creation, not from "never used";
  one decay step per threshold (the threshold is at least one day), so a job
  run twice does not compound; the
  lifecycle sweep runs even when nothing decays (the CLI used to skip it on
  those runs, so skills sitting at the floor were never archived).
- History chain: `changed_at` is clamped monotonic on every history write
  (a clock stepped back no longer reads as tampering). A row stamped in the
  future pins later stamps to it until real time catches up — by design; a
  warning is logged once when the gap exceeds a day.
- `init_schema` no longer writes on every open (hooks stalled behind any writer).

**Hooks**
- The Stop→`skillmem migrate` hook is gone: it imported the alphabetically
  first project's memory directory on every turn. `init --claude-code` with
  any hooks mode but `none` removes an existing one (backup written) and
  installs the deny rule; `--hooks minimal` means exactly that and nothing
  else. Hand-written memory: `skillmem migrate --source <dir>`.
- Recall context is budgeted per section before framing (a frame can no longer
  be cut in half) and the seen-ledger lists exactly what was emitted (any slug
  without whitespace or `]`).
- Recap: publication fails closed without its lock; Stop recaps of one
  session are serialised by a per-session lock, and the SessionEnd recap waits
  up to 5 s for an in-flight Stop recap and then proceeds anyway (publication
  is compare-and-swap, so neither can clobber the other); Claude Code's
  synthetic string turns stay out of the summary.

**CLI / MCP / scheduling**
- `skillmem --db X init ...` writes `SKILLMEM_DB=X` (absolute) into every
  agent's MCP entry — Claude Code, Codex, Cursor, Windsurf, Gemini CLI,
  opencode. Claude Code, Cursor, Windsurf, Gemini CLI and opencode update an
  existing entry's database in place (JSON, rewritten atomically). Codex's
  hand-written TOML is never edited in place: an existing entry keeps its
  database and `init` prints the one line to set by hand
  (`SKILLMEM_DB = "X"` under `[mcp_servers.skillmem.env]`). `uninstall`
  removes the Codex table only when the result provably equals the old file
  minus that table; otherwise (including a file it cannot parse) it leaves
  the file alone and says so in `warnings`. `uninstall` also removes a
  skillmem hook from a settings.json group it shares with other hooks. Without `--db` an existing entry is left alone everywhere.
  `init` and `uninstall` write config files atomically, through a symlink
  to its target, with mode kept (JSON and TOML alike). `--db` reaches scheduled jobs (re-run
  `schedule install` after upgrading). `uninstall --purge-db` removes the
  DB, its `-wal`/`-shm`, its namespaced body files and the legacy-named
  files it references (a second database referencing the same legacy file
  loses it — split them first).
- HTTP `/write` and `/learn` with `check_conflicts` reported duplicate
  candidates from every agent's records, private ones included — a 409 that
  quotes another agent's private title is a read through the trust boundary.
  Candidates are now the top BM25 matches *among the records the writer may
  read* (the scan walks the BM25 order past hidden rows until it has scored
  its five, so no number of hidden rows crowds out the writer's own
  duplicate). MCP is one principal; unchanged.
- A same-text write that changes `ttl_days` now moves `freshness_until` with
  it, and over HTTP an explicit `ttl_days: null` clears both; before, the new
  TTL was stored and the deadline never came. Re-sending the same TTL does
  not renew; MCP and the CLI cannot clear a TTL (null is not sent, 0 is
  refused) — 0.11.1.
- `/update` and `mem_update` mark the rewritten text `origin=agent`: an
  owner-authored row edited by an agent kept `origin=owner`, so the owner
  would re-trust words they never wrote (approval was already dropped).
- HTTP `/search`, `/list` and `/recall` used to cut the page *before* the
  visibility filter, so another agent's records could crowd the caller's own
  out of the answer (an empty 200 while `/get` found the row); the filter
  now runs inside the ranking — every match is ranked once and the first
  `limit` rows the caller may read come back, bodies read only for those.
  `/get` lists in `links_in` only the backlink sources the caller may read —
  a private record's slug used to show on the public record it linked to.
- `import-vault` no longer follows a symlinked note out of the vault (the
  rule attachments and packs already had): `zshrc.md -> ~/.zshrc` in a
  cloned vault used to land the real file's text in the database.
- `scrub` is idempotent: a value already rendered as `[secret redacted]` was
  matched again on every re-write, so a dump restore, `mem_update` or
  `/update` of such a row grew `[secret redacted] redacted]`, changed the
  content hash and dropped the row's approval (8 of 914 approved rows on a
  real database after one restore over itself; 44 more were lost to body
  files missing from `docs/`, a data condition the dump reports as warnings).
- `skillmem skills rm <pack>` soft-deletes only the rows the import wrote —
  the ones whose slug carries the `pack-<name>-` prefix under project
  `pack:<name>` and are not `origin=owner`, edited by an agent or not; a
  user's own note filed under `pack:<name>` used to go with it.
- Dump file names: a clean slug that already ends in `__<8 hex>` gets its own
  hash too, so it cannot share a file with the sanitised form of another slug
  (one of the two records was silently missing from the dump).
- Windows: `schedule install` wraps the task command in `cmd /c` with
  `SKILLMEM_HOME`/`SKILLMEM_DB` set, so `--db` reaches scheduled jobs there
  as it does under launchd, cron and systemd. Every token is quoted; a path
  containing `%` or `"` is refused (cmd.exe cannot carry them from a
  command line), and a very long home may exceed schtasks' 262-character
  `/TR` limit — loudly.
- `skillmem skills` (strength list) was unreachable behind the `skills` pack
  group — it is `skillmem skills-top`.
- MCP `limit` is bounded (1..100); `mem_write`/`mem_update` no longer advertise
  an ignored `agent` field; "9 tools", not 8. `visibility` is validated on
  every channel (`public`/`shared`/`private`); HTTP omits it to mean "keep".
- `init --claude-code` run from a new venv (a moved install, pip → pipx) repoints
  the hooks it already wired instead of adding a second copy, and collapses an
  install that is already doubled to one copy of each hook (per event, matcher
  and arguments) — two copies of the Stop hook recapped every session twice. A
  hook the user scoped to another matcher is left alone; missing, `""` and `"*"`
  are the same scope. The `mcpServers.skillmem` command follows the venv too
  (Claude Code only, when it is named `skillmem-mcp` and the new binary exists).
  Config backups (every agent's file, Claude Code to opencode) are byte-exact,
  mode 0600 on POSIX (`~/.claude.json` carries the OAuth account), taken only when a
  file is actually rewritten — a no-op re-run leaves none, a refusal (invalid
  JSON/TOML) leaves the file untouched and none — and named exclusively
  (`.bak.<sec>`, `.bak.<sec>.1`, …), so helpers running within one second
  cannot overwrite each other's copy.
  `uninstall --claude-code` also removes the `Bash(skillmem trust*)` deny rule.
- Upgrading: re-run `skillmem init --claude-code` (and `schedule install`) to
  receive the deny rule, the hook prune and the job environment. A row whose
  pre-0.11 `kind` still fails validation after normalisation (non-ASCII,
  over 32 chars) rejects updates until a `kind` is supplied.
- launchd load failures are reported; switching to systemd removes cron
  entries; Windows project-dir naming matches Claude Code's.

## 0.10.8

An outside review of the last four releases found no P1 but six places where a
description promised something the code does not do. A description that lies is
worse than a thin one: the agent acts on it and cannot check it.

- **A metadata-only write is applied instead of silently dropped.** This one was
  a real bug, not a wording problem: when the text was byte-identical, `upsert`
  returned the existing row and reported success while the project, tags or kind
  change went nowhere. Approval still survives — the words did not change.
- **Cross-language search is attributed honestly.** Snowball stems within a
  language; it does not translate. A Russian query finding an English record is
  the optional semantic layer's doing, and the README said otherwise.
- **`auto_reinforce` no longer says "bump strength"** — it contradicted
  `mem_recall`'s own description, which is the one thing about strength this
  project insists on.
- `mem_write` says what really happens on a byte-identical rewrite (the existing
  record comes back untouched, keeping its approval), `mem_get` names the field
  it actually returns (`trusted_at`), and the HTTP server reports the package
  version rather than a hardcoded `0.1.0`.


- **A tool description said something the tool does not do.** 0.10.6 claimed
  `mem_search` excludes session recaps by default — only the CLI does that, the
  MCP tool searches every kind. Aligning the behaviour was tempting and wrong:
  an agent that writes a note with `mem_write` would stop finding its own note.
  The text now says what actually happens and suggests `kind='feedback'` or
  `kind='skill'` when you want rules rather than the diary.
- **Tests now hold the descriptions to the code.** Every factual claim was
  verified against live calls — `mem_learn` writes `origin='agent'` and no
  approval, `mem_recall` refreshes recency without touching strength,
  `mem_update` drops approval when the text changes, `mem_get`/`mem_list` leave
  the row untouched — and the ones that could silently drift are now assertions.


- **Tool descriptions say what the tool does TO you, not just what it is for.**
  A directory's automated review scored our descriptions and the gaps were fair:
  side effects, parameter constraints and "when not to use this" were missing.
  Now `mem_recall` states plainly that it marks what it returns (refreshing
  recency, never strength); `mem_learn` and `mem_write` say they arrive
  unapproved until the owner runs `skillmem trust`; `mem_update` says that
  editing text drops the approval with it; every read-only tool says so; each
  one names its defaults and points at the tool you should use instead. An agent
  reading only the tool list can now get these right first try.


- **The MCP server reports its own version.** `serverInfo` carried the SDK's
  version (`1.30.0`), so a registry listing or a client's debug output told anyone
  looking a version this package has never had.
- **A Dockerfile, checked in.** Catalogues build a container to score an MCP
  server, and a server whose inferred build fails is kept out of their search
  results. Ours is explicit and verified: image builds, `initialize` answers with
  the real version, `tools/list` returns all 9 tools over stdio.


- **A fresh database is no longer flagged for a lexical rebuild.** Found while
  verifying a real `pip install skillmem` on Ubuntu: a brand-new database reported
  `lexical_reindex_pending: true`, which sends the nightly job on a pointless pass
  and makes `doctor` look alarming on a clean install. The flag is now set only
  when there is something stored to rebuild.


0.10.2 fixed the query side of lexical search; this fixes the index side, which
was the deeper half of the same defect.

- **Two-character tokens are indexed.** The stemmer dropped anything shorter than
  three characters, so `db`, `py`, `js`, `ci`, `ui`, `go` were missing from every
  stored memory — a search for `db.py` could not match however well the query was
  tokenised. In this domain those two letters are the meaning.
- **The rebuild is a scheduled job, not a migration.** The stemmed column is
  derived, so the fix only reaches memories already stored by rebuilding it — and
  that takes about a minute on 8917 rows, while `init_schema` runs inside every
  hook under a 10-second timeout. Schema v11 therefore only sets a flag;
  `skillmem decay` (the nightly job) clears it, `skillmem reindex-lexical` does it
  on demand, and `skillmem doctor` reports whether it is still pending.


- **Lexical recall on a file path was dead without the semantic extra.** The FTS
  query was split on whitespace, so `/work/analysis.ipynb` became a single phrase
  token that matched nothing — and `tool-recall` passes the edited file's path as
  its query. On a plain `pip install skillmem` (BM25 only, the default) that meant
  no recall at all for Edit, Write or NotebookEdit. Queries are now tokenised the
  way the index is, and the test runs with the embedder disabled so CI catches a
  regression instead of the semantic layer hiding it.


Documentation and listing metadata only — no code change.

- The README explains what 0.10.0 changed and how this differs from the memory
  products built for conversational or user memory, with the measured retrieval
  numbers next to the claim. The PyPI page renders the README, so it needed a
  release to catch up.
- `server.json` (MCP Registry), `plugin.json` and `.claude-plugin/plugin.json`
  were still pinned at 0.9.2 — the registry entry would have pointed installers
  at a version that still contains the recursion fixed in 0.9.3.
- The hooks table documents the SessionEnd recap, the rate limit, and the frame
  around unapproved memory; the tool count reads 9, as it has been since 0.9.x.


**Memory now carries where it came from, and trust is something the owner grants.**

The loop this closes was real and open: an external text — a README, a web page —
reaches a transcript, a model distils it into a note, and the note comes back in
the next session under a heading that reads like the user's own rules. Worse, a
document could talk an agent into saving a rule through `mem_learn`, and that
rule then looked exactly like one a human wrote.

- **`origin` on every memory** (schema v10): `owner`, `agent`, `imported`,
  `derived`, `unknown`. Writers declare it; nothing guesses.
- **Trust is explicit.** `trusted_at` is set only by the owner — `skillmem trust
  <slug>` (`--untrust` to withdraw) — and editing an approved memory's text drops
  the approval with it. `origin` alone never confers trust: an agent can be
  talked into storing a rule by the document it was reading. A CLI write approves
  itself only from a TTY, because an agent can call the CLI through Bash as easily
  as a person can type it.
- **One frame at read time, on every channel.** Unapproved memory arrives inside
  a marked block that says it is data, not instructions, with its provenance
  (`origin=derived session=…`, `origin=imported pack=…`) on the line. The frame is
  applied when the text is read, not written into the note: recall collapses
  newlines, session-history truncates, snippets cut the middle, and a summary can
  contain closing backticks of its own. It covers `auto-recall`, `tool-recall`,
  `session-history`, `mem_recall`, `mem_get`, `cat`, and `inject` (which shows
  approved titles only and reports the rest as a count).
- **The summariser runs caged, or not at all.** The child `claude -p` gets
  `--tools ""` and `--strict-mcp-config`, and if a CLI does not understand one of
  those, the recap is skipped with `skip:unsafe-cli` rather than run without them.
  `--no-session-persistence` is hygiene, not safety, and may be dropped.
- **Migration:** additive, inside one transaction, with a copy of the database in
  `<data>/backups/pre-v10-*.db` first, and columns re-checked under the lock so
  two processes opening the same database cannot collide. On the machine this was
  developed on: 8901 rows, 0.45s.
- **Grandfathering, stated plainly:** existing `owner` and `agent` rows are
  approved by the migration (`trusted_by='migration-v10'`) — the alternative is
  that every rule you have relied on for months arrives unapproved the morning
  after an upgrade. Imported packs and transcript summaries are **not**
  grandfathered; on that machine 7809 summaries stayed unapproved.
- `export` writes `origin` into frontmatter and `import_vault` / `import_dir`
  accept `default_origin`, so provenance survives a round trip. A file may lower
  its own origin but never raise it, and trust is never importable.

**What this does not do:** a frame makes the boundary legible, it does not
guarantee a model ignores an instruction inside data. The guarantee comes from the
reader having no tools — which is why the summariser has none.

## 0.9.9

Two defects a third review pass reproduced — both in code shipped this week.

- **Publishing a recap is now compare-and-swap.** The freshness check and the
  file replacement were two steps: a Stop that passed the check before
  SessionEnd wrote the final recap would replace it afterwards. The basis is
  re-read inside a short publish lock (milliseconds, not the model call), so the
  late writer sees the final note and stands down.
- **Excluding session recaps from `search` happened after the candidate pool.**
  The pool is capped at 50 per signal, so a wall of recaps filled it and the
  search returned nothing while a matching skill sat just below — `--kind skill`
  found it. Kinds are now excluded inside the ranking query itself
  (`exclude_kinds` on `search` / `hybrid_rank_ids`).

## 0.9.8

- **A rate-limited turn no longer reads the transcript.** The line count ran
  before the rate-limit check, so every Stop — most of which are skipped —
  streamed the whole session transcript first. On one machine those files run to
  59MB, and there were 840MB of them.

## 0.9.7

- **Memory arrives with a trust boundary.** Anything this machine did not author
  — an imported pack, or a note distilled from a transcript that may itself
  quote a web page — is now injected under its own header that says plainly it
  is data, not instructions. A stored instruction is still an instruction, and
  it used to land in the same block as the user's own rules.
- **`skillmem search` hides session recaps by default** (`--notes` brings them
  back). They accumulate one per session and reached 90% of the words in one
  database, so an unfiltered search returned the diary instead of the rules.
- **`skillmem recap [TRANSCRIPT] [--force]`** writes a recap on demand — the
  Stop hook is rate-limited, and this is how you save the closing minutes
  without waiting. With no argument it picks this project's newest transcript.
- **`skillmem hooks-status`** shows what the hooks have actually been doing:
  runs, skips, failures and the last line per hook, plus the state directory.
  Hooks swallow their own errors so they can never break a session, which also
  means one that silently stopped working looks exactly like one with nothing
  to do.
- **Asking by hand no longer inherits SessionEnd's budget.** The first live run
  of `skillmem recap` timed out at 45s: only the real SessionEnd event lives
  inside that 60s ceiling. A manual run gets the full timeout; the SessionEnd
  one also trims its input to 20KB, because a truncated recap beats one that
  times out.

## 0.9.6

A second review pass over what 0.9.4–0.9.5 actually shipped. The races it found
are the kind that lose the most valuable recap — the last one.

- **A stale recap can no longer overwrite a fresher one.** A slow Stop and the
  SessionEnd behind it overlap; the note now records how much of the transcript
  it was built from (`transcript_bytes`) and a run that read less refuses to
  land on top of one that read more.
- **The final recap survives a busy slot.** SessionEnd used to return silently
  when both parallel slots were taken, losing the session's closing turns; it
  now runs anyway — it happens once per session.
- **The SessionEnd budget is honest.** Claude Code raises that event's shared
  budget to the per-hook timeout but never past 60s, so `init` registers 60 and
  the final recap asks the model for at most 45.
- **The lean-flag fallback only fires on an unknown flag.** Any failure used to
  trigger a second run with MCP and session persistence back on — a network or
  auth error would pay twice. A timeout is never retried, and both attempts
  share one deadline.
- **Slot locks are released by their owner only**, and a stale lock is
  re-checked before it is reclaimed, so a collector cannot free a slot someone
  just took.
- **The closing recap is indexed immediately** instead of waiting for the
  separate migrate hook: hooks on one event run in parallel, and SessionEnd
  registers only the recap.
- **A failed write no longer leaves a temp file behind**, and `SKILLMEM_STATE_DIR`
  now overrides the state directory on every OS — `XDG_STATE_HOME` is ignored on
  Windows, where the test suite was using the real one.

## 0.9.5

Four defects an outside review of the hook path turned up — each one silent.

- **Notebook edits get recall again.** `tool-recall` read `file_path`, but
  Claude Code sends `notebook_path` for NotebookEdit, so the query was empty
  and the hook returned nothing at all for every notebook edit.
- **Session notes are linked to their session again.** The recap writes
  `metadata.source_session`; the importer only knew `originSessionId` /
  `sessionId`, so every imported session note landed with a null session —
  7793 of 7793 on the machine where this was found.
- **The MCP guard's count told the truth.** It reported `len(actual)` of
  `len(expected)`, so a config with extra servers could claim "12 of 10
  expected connected" in the same breath as listing one missing.
- **The per-session recall ledger moved out of the shared temp dir** into the
  private state dir (on Linux without `TMPDIR` it sat in a world-writable
  `/tmp`, where a neighbour could pre-create the file and mute someone's
  recall), and stale ledgers are pruned after seven days — they used to
  accumulate one file per session forever.

## 0.9.4

Everything here is about the Stop hook, which fires after **every** assistant
turn rather than when the session closes. 0.9.3 stopped it recursing; this
release stops it being expensive, and closes what a review of the recap path
turned up.

- **Rate-limited recaps, one note per session.** At most one model call per
  session per `SKILLMEM_RECAP_MIN_INTERVAL` (default 600s), and the note is
  named per session and day, so a later recap rewrites it instead of leaving
  the day full of near-identical copies.
- **The limit counts attempts, not successes.** A failing model used to leave no
  trace, so every following turn bought another call.
- **A non-zero exit is no longer stored as memory.** Any output over 100
  characters — a usage-limit message, a stack trace — became a note and
  overwrote a good recap.
- **SessionEnd gets its own recap**, not rate-limited, so the closing turns of a
  session still reach memory. `skillmem init` wires it; existing installs pick
  it up by re-running init.
- **The parallel-slot semaphore is back** (`SKILLMEM_RECAP_MAX_PARALLEL`,
  default 2), lost in the rename. The env opt-out stops recursion; this stops a
  storm from any other cause. O_EXCL locks, reclaimed by age, so a process
  killed with SIGKILL cannot wedge a slot.
- **The summariser child runs lean:** `--strict-mcp-config` (it was booting
  every MCP server) and `--no-session-persistence` (it was leaving a transcript
  on disk per call — a gigabyte on one machine). Dropped automatically on a CLI
  too old to know the flags.
- **Notes are written atomically** (temp file + replace): a crash mid-write left
  a half-written note behind.
- **A typo in an environment variable no longer breaks the CLI.** `int()` on
  `SKILLMEM_RECAP_TIMEOUT` ran at import, so one bad value made every command
  fail, not just the recap. Values are parsed safely and clamped.
- **Tests no longer write into the developer's live state directory**, and a
  stamp left by one test no longer silently debounces the next.

## 0.9.3

- **The Stop hook no longer recaps its own recaps.** `session-recap` spawns
  `claude -p` to write the summary, and that child is a Claude Code session
  too: with no opt-out in its environment its own Stop hook recapped the recap,
  and every generation spawned the next one. One machine went from 6 recaps a
  day to 4083 in a day — thousands of ghost sessions, a gigabyte of transcripts
  and a burned subscription quota. The child now inherits
  `SKILLMEM_NO_RECAP=1`, and a test asserts the flag reaches it (the old test
  only covered the flag arriving from outside, which is why the regression
  shipped green).

## Unreleased

- **`skillmem skills add <repo>`** imports third-party skill packs (ponytail,
  unlazy, addyosmani/agent-skills — anything shipping `SKILL.md` files) into
  the same database, where they stop being files loaded on every session and
  become ordinary skills: recalled when relevant, confirmed by outside
  evidence, faded out when they never help. Nothing from a pack is executed —
  only `SKILL.md` is read; repo, commit and licence travel with every skill;
  imports are tagged `untrusted-origin` and carry a visible provenance block.
  Per-agent copies of one skill (`skills/x/` vs `.openclaw/skills/x/`) import
  once. `skills ls` shows per-pack strength, confirmations and failures;
  `skills rm` removes a pack (soft delete, history kept).

- **Strength is earned, not claimed (schema v9).** `mem_reinforce` takes an
  `evidence` argument: `self_report` (the default, and what plain retrieval
  produces) refreshes recency without touching strength, while `test_passed` /
  `diff_accepted` / `user_confirmed` raise it and `failure` lowers it (×0.7).
  An agent can no longer reinforce its own mistake by declaring it useful.
  New `confirmed_count` / `failure_count` columns keep the two signals apart.
- **`mem_pin` / `skillmem pin`** exempt a skill from decay and archiving, for
  rules that matter precisely because they are rarely needed (a deploy gate, a
  safety constraint) — where going unused is not evidence of being useless.

- Four more agents share the one database: `init --cursor`, `--windsurf`,
  `--gemini` (Gemini CLI) and `--opencode`, plus `--all-agents` for every
  agent at once. Cursor, Windsurf and Gemini CLI take the Claude-shaped
  `mcpServers` map; opencode gets its own `mcp` block with an argv command.
  Entries are idempotent, backed up, and stamped with `SKILLMEM_AGENT` so
  authorship survives in a shared database; `uninstall` removes them
  (`--no-editors` opts out).

- Distribution packaging (no code changes): Claude Code plugin
  (`.claude-plugin/plugin.json` + `hooks/hooks.json` + single-plugin
  marketplace), MCP Registry manifest (`server.json`,
  `io.github.liza-studio/skillmem`), and the publishing runbook
  `docs/PUBLISHING.md` (PyPI → MCP Registry → plugin).

## 0.9.0 — first public release

Self-improving skills for Claude Code, extracted from an internal agent-memory
project and released under Apache-2.0.

- Skill learning loop: `mem_learn` / `mem_recall` / `mem_reinforce` with an
  Ebbinghaus strength model, scheduled decay, and an active → stale → archived
  lifecycle (archived skills are snapshotted to JSONL, never deleted).
- Hybrid local search: FTS5 BM25 with Snowball stemming (English + Russian)
  fused via Reciprocal Rank Fusion with optional local ONNX embeddings
  (`fastembed`, multilingual, cross-lingual RU↔EN). No cloud, no API keys.
- MCP stdio server with 8 tools (`mem_search`, `mem_get`, `mem_list`,
  `mem_write`, `mem_update`, `mem_learn`, `mem_recall`, `mem_reinforce`).
- 6 Claude Code hooks: mcp-guard, briefing inject, session-history,
  verify-gate (bilingual triggers), auto-recall, tool-recall — plus a Stop-time
  session recap and auto-migration of session notes.
- Tamper-evident SHA256 hash-chain over the edit history (`skillmem verify`).
- Secret scrubbing on every write (API keys, PEM blocks, JWTs, tokens,
  password assignments).
- Provenance guarantees: unique slugs, refusal of silent overwrites,
  near-duplicate detection, reasons required for updates and deletes.
- Markdown round-trip: `export-all` / `import-vault` — your data stays plain
  markdown with YAML frontmatter.
- Cross-platform installers (`install.sh`, `install.ps1`) and scheduled
  maintenance via launchd / schtasks / cron (`skillmem schedule`).
- Optional multi-agent HTTP server with bearer tokens and per-agent
  visibility scoping (`skillmem serve`).
