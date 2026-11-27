"""tool-recall: what a tool call is searched by, and when it stays silent.

The whole command (or path) used to be the query, and the search is an OR of
its words: a directory on the way to a file, a flag, a `cd` were all terms,
one shared word was a match, and a record could come back after every prompt
of a session.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from skillmem import hooks as H
from skillmem import storage as S
from skillmem.cli import main as cli_main


@pytest.fixture
def log(memhome: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "hooks.log"
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(path))
    for name in ("SKILLMEM_TOOL_RECALL_MIN_MATCH", "SKILLMEM_TOOL_RECALL_SESSION_LIMIT"):
        monkeypatch.delenv(name, raising=False)
    return path


def _put(conn, slug: str, title: str, body: str, kind: str = "skill") -> None:
    S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=title, body=body))
    conn.execute("UPDATE memory_items SET strength = 0.9 WHERE slug = ?", (slug,))


@pytest.fixture
def db(memhome: Path, log: Path) -> Path:
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    _put(conn, "skill-nginx-reload", "Reload nginx after a config change",
         "trigger: nginx config edited; steps: nginx -t, then systemctl reload nginx.")
    _put(conn, "feedback-git-push", "Never push without asking",
         "git push to origin only after the owner says so.", kind="feedback")
    _put(conn, "skill-lab-layout", "Where the lab lives",
         "The stand is in /home/work/lab under venv; projects sit in the lab directory.")
    _put(conn, "skill-hooks-watchdog", "The watchdog in hooks.py",
         "trigger: editing hooks.py; steps: keep the watchdog armed on every path.")
    conn.commit()
    conn.close()
    return path


def _hook(db: Path, name: str, payload: dict, env: dict | None = None) -> str:
    result = CliRunner().invoke(cli_main, ["--db", str(db), "hook", name],
                                input=json.dumps(payload, ensure_ascii=False),
                                env=env or {}, catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


def _bash(db: Path, command: str, session: str = "s1", env: dict | None = None) -> str:
    return _hook(db, "tool-recall", {"session_id": session, "tool_name": "Bash",
                                     "tool_input": {"command": command}}, env)


def _events(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").split("\n") if line]


def _terms(command: str) -> tuple[list[str], list[str]]:
    terms = H._tool_terms("Bash", {"command": command})
    return terms.core, terms.files


# --------------------------------------------------------------------------- #
# what a call is searched by
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("command, words, files", [
    # directories, flags and the shell's own words are not what a call is about
    ("cd /home/work/lab/skillmem && ls -la", [], []),
    ("git push origin fix/0.14", ["git", "push", "origin"], []),
    ("~/lab/venv/bin/python -m pytest -q tests/test_hooks.py -k recall 2>&1 | tail -5",
     ["pytest", "recall"], ["test_hooks.py"]),
    # a command keeps its name and loses its directory
    ("/usr/local/bin/skillmem verify --format=json", ["skillmem", "verify"], []),
    # (an option's value given as a separate word cannot be told from an argument)
    ("skillmem verify --format json", ["skillmem", "verify", "json"], []),
    # a file among the arguments keeps its name, a directory does not
    ("cat /etc/nginx/sites-enabled/shop.conf", [], ["shop.conf"]),
    ("rsync -a /var/www/shop/ /mnt/backup/shop", ["rsync"], []),
    # assignments, redirections and their targets, numbers, hashes
    ("FOO=1 BAR=x timeout 30 ./venv/bin/skillmem recap < in.json > /dev/null 2>&1",
     ["skillmem", "recap"], []),
    ("git show 81b6ec6 --stat", ["git", "show"], []),
    ("docker logs --tail 200 3f2a9c1b7d44", ["docker", "logs"], []),
    # a quoted message, pattern or script is not the command
    ('git commit -m "fix the recall hook: nginx threshold"', ["git", "commit"], []),
    ('grep -rn "nginx_reload" src/ | head', [], []),
    ("grep -n reload /etc/nginx/nginx.conf", [], ["nginx.conf"]),
    ('python3 -c "\nimport nginx\nprint(nginx.reload)\n"', [], []),
    ("sqlite3 db/memory.db 'select count(*) from memory_items'", ["sqlite3"], ["memory.db"]),
    # ... unless it is the command line handed to a shell
    ("ssh deploy@10.0.0.5 'systemctl restart nginx && journalctl -u nginx -n 50'",
     ["ssh", "systemctl", "restart", "nginx", "journalctl"], []),
    ("ssh deploy@api.example.org uptime", ["ssh", "uptime"], ["api.example.org"]),
    # ... which an option's value is not, nor a script's argument
    ('ssh -o "StrictHostKeyChecking no" shop "docker compose pull"',
     ["ssh", "shop", "docker", "compose", "pull"], []),
    ('bash deploy.sh "nginx reload"', [], ["deploy.sh"]),
    ('docker exec -it shop sh -c "alembic upgrade head"',
     ["docker", "exec", "shop", "alembic", "upgrade", "head"], []),
    ("ssh shop 'bash -lc \"git push origin\"'", ["ssh", "shop", "git", "push", "origin"], []),
    ('bash "-c" "git push origin"', ["git", "push", "origin"], []),
    ("eval 'git push origin'", ["git", "push", "origin"], []),
    # ... and inside it a quoted message is a message again
    ('bash -c "git commit -m \\"nginx reload\\" && git push"', ["git", "commit", "push"], []),
    # a here-document's body is data
    ("cat <<'EOF' > /tmp/job.py\nimport nginx\nnginx.reload()\nEOF\npytest /tmp/job.py",
     ["pytest"], ["job.py"]),
    # an address keeps its host, whole
    ("curl -s https://api.example.org/v2/items?limit=5", ["curl"], ["api.example.org"]),
    ("scp build.tar.gz deploy@shop:/var/www/", ["scp", "shop"], ["build.tar.gz"]),
    # comments, variables, command substitution
    ("npm run build # then restart nginx", ["npm", "run", "build"], []),
    ("kubectl rollout restart $DEPLOYMENT -n $(cat ns.txt)",
     ["kubectl", "rollout", "restart"], ["ns.txt"]),
    ("diff <(sort old.txt) new.txt", ["diff"], ["old.txt", "new.txt"]),
    ('vim "$PROJECT/settings.py" $HOME/.bashrc $FOO', ["vim"], ["settings.py", ".bashrc"]),
    # an assignment before the command, quoted or not
    ('NODE_ENV="production" PGPASSWORD=s3cret npm publish', ["npm", "publish"], []),
    # the end of a command and a redirection in one breath
    ("docker compose;>out.log git push 2>&1 |& tee push.log",
     ["docker", "compose", "git", "push"], ["push.log"]),
    # an unclosed quote quotes the rest
    ("git push origin 'unclosed && rm", ["git", "push", "origin"], []),
    # a name that names nothing, a pattern
    ("wc -l *.py a.py", [], []),
    ("pytest hooks*.py test_[ab].py", ["pytest"], []),
    ("rm nginx* reload?", [], []),
    # short names are names; two that differ by an ending are two
    ("vim db.py go.mod", ["vim"], ["db.py", "go.mod"]),
    ("diff policy.json policies.json", ["diff"], ["policy.json", "policies.json"]),
    ("systemctl restart nginx.service", ["systemctl", "restart"], ["nginx.service"]),
    ("pytest /srv/tests/test_hooks.py::test_x test_api.py::test_y", ["pytest"],
     ["test_hooks.py", "test_api.py"]),
    # noise as a command, a word as an argument
    ("test -f x.py && npm test", ["npm", "test"], []),
    ("kubectl exec -it shop-0 -- env", ["kubectl", "exec", "shop", "env"], []),
    # three letters are a word even where the stemmer leaves two
    ("aws ecs update-service --cluster prod", ["aws", "ecs", "update", "service", "prod"], []),
    # a variable is no command; a message is no path for starting with a dot
    ('"$EDITOR" notes.txt && sh -c "$CMD"', [], ["notes.txt"]),
    ('git commit -m ".env was leaked" && docker run --name="shop" nginx',
     ["git", "commit", "docker", "run", "nginx"], []),
    ("vim /srv/app/settings.py:42 src/views.py:7:3", ["vim"], ["settings.py", "views.py"]),
    # one quoted word is a message too, not a file and not a subcommand
    ('git commit -m "hooks.py"', ["git", "commit"], []),
    ("git commit -m 'deploy'", ["git", "commit"], []),
    # ... unless it is no option's value: quotes around one word change nothing
    ('pytest "test_hooks.py" && git push origin "main"',
     ["pytest", "git", "push", "origin", "main"], ["test_hooks.py"]),
    # a quoted path is a path, a quoted address an address
    ('pytest "/srv/my project/test_hooks.py"', ["pytest"], ["test_hooks.py"]),
    ('"/opt/my tools/bin/deployer" --now', ["deployer"], []),
    ("curl -s 'https://api.example.org/v2/items?limit=5&page=2'", ["curl"],
     ["api.example.org"]),
    # `<<` inside quotes opens nothing; a here-document may end at a number;
    # two on a line are two bodies
    ("echo '<<EOF'\ngit push origin", ["git", "push", "origin"], []),
    ("cat <<123\nnginx reload\n123\ngit status", ["git", "status"], []),
    ("cat <<A <<-B\nnginx\nA\nreload\n\tB\ngit status", ["git", "status"], []),
    ("psql <<<'select nginx' && git status", ["psql", "git", "status"], []),
    ("cat <<EOF\nnever closed\ngit status", [], []),
    ("cat <<EOF\n  EOF\ngit push origin\nEOF\ngit status", ["git", "status"], []),
    ("cat <<-EOF\n\tnginx\n\tEOF\ngit status", ["git", "status"], []),
    ("cat <<'-EOF'\nnginx\n-EOF\ngit status", ["git", "status"], []),
    # a message with a slash in it is still a message
    ('git commit -m "fix watchdog in skillmem/hooks.py"', ["git", "commit"], []),
    # what has a slash and does not start as a path may be no path: its last part stays
    ("kubectl rollout restart deployment/shop-api",
     ["kubectl", "rollout", "restart", "shop", "api"], []),
    ("docker pull bitnami/postgresql:16", ["docker", "pull", "postgresql"], []),
    ("git checkout feature/nginx-reload", ["git", "checkout", "nginx", "reload"], []),
    ("git clone git@github.com:acme/shop.git", ["git", "clone"], ["shop.git"]),
    ("rm -rf /var/lib/docker ./build ~/cache", [], []),
    # files known by a name without an extension
    ("cat .env && git add .env Dockerfile", ["git", "add"], [".env", "Dockerfile"]),
    ("source ~/.bashrc", [], [".bashrc"]),
    ("vim /srv/bin/deploy", ["vim"], []),
    # a stopword in the plural is the same stopword
    ("skillmem hooks-status --lines 50", ["skillmem", "status"], []),
    # a continued line is one command
    ("docker compose \\\n  up -d", ["docker", "compose"], []),
    ("", [], []),
])
def test_a_bash_call_is_searched_by_what_it_does(command, words, files):
    assert _terms(command) == (words, files)


def test_the_words_are_kept_command_by_command():
    terms = H._tool_terms("Bash", {"command": (
        "cd /srv/app && git pull origin main; docker compose up -d | tee up.log\n"
        "ssh shop 'git status && docker ps'")})
    assert terms.core == ["git", "pull", "origin", "main", "docker", "compose", "ssh", "shop",
                          "status"]
    assert [g for g in terms.groups if g] == [
        ["git", "pull", "origin", "main"], ["docker", "compose"], ["ssh", "shop"],
        ["git", "status"], ["docker"]]


@pytest.mark.parametrize("command, groups", [
    # a `$(...)` in the middle of a command does not end it
    ("git -C $(pwd) push", [["git", "push"]]),
    ("docker exec $(docker ps -q -f name=shop) alembic upgrade",
     [["docker", "exec", "alembic", "upgrade"], ["docker", "name", "shop"]]),
    ("(cd /srv && make build) && git push", [["make", "build"], ["git", "push"]]),
    ("git push origin))) && make build", [["git", "push", "origin"], ["make", "build"]]),
])
def test_a_substitution_is_a_command_inside_a_command(command, groups):
    terms = H._tool_terms("Bash", {"command": command})
    assert [g for g in terms.groups if g] == groups


@pytest.mark.parametrize("command, groups", [
    # what double quotes substitute is run: the words around it are not
    ('echo "$(git push)"', [["git", "push"]]),
    ('echo "`git push`"', [["git", "push"]]),
    ('OUT="$(docker compose up)"', [["docker", "compose"]]),
    ('echo "done: $((1 + 2)) $(kubectl apply -f x.yaml)"', [["kubectl", "apply"]]),
    ('git commit -m "$(cat notes.txt)" && git push', [["git", "commit"], ["git", "push"]]),
    # the command it stands in goes on with what it had: its option, its redirection
    ('sh -c "docker compose up $(cat f)"', [["docker", "compose"]]),
    ('make build > "$(mktemp)" && git push', [["make", "build"], ["mktemp"], ["git", "push"]]),
    ('echo "$(git push" ; make build', [["git", "push"], ["make", "build"]]),
    ('echo "$(make (build" ; git push)', [["make"], ["build"], ["git", "push"]]),
    # a substitution before the command is not that command
    ('OUT="$(docker compose up)" make build', [["docker", "compose"], ["make", "build"]]),
    ('OUT=$(docker compose up) make build', [["docker", "compose"], ["make", "build"]]),
    ("""echo "$(printf ')'; git push)" """, [["git", "push"]]),
    # the word that ends a here-document runs nothing
    ('cat <<"$(git push)"\ntext\n$(git push)\n', []),
    # the text of a here-document in it is text, whatever brackets it has
    ('git commit -m "$(cat <<\'EOF\'\nfix: two things\n1) `git push` no longer\nEOF\n)"',
     [["git", "commit"]]),
    ('echo "$(cat <<EOF\n:) `docker ps`\nEOF\n) $(git push)"', [["git", "push"]]),
    # single quotes and an escaped `$` substitute nothing
    ("echo '$(git push)'", []),
    ('echo "\\$(git push)"', []),
])
def test_a_substitution_inside_double_quotes_is_a_command_too(command, groups):
    terms = H._tool_terms("Bash", {"command": command})
    assert [g for g in terms.groups if g] == groups


def test_a_quoted_substitution_reaches_the_record(db, log):
    assert "feedback-git-push" in _bash(db, 'echo "$(git push origin main)"')


def test_the_terms_of_a_long_command_are_bounded():
    words = " ".join(f"word{chr(97 + i)}" for i in range(26))
    names = " ".join(f"name{chr(97 + i)}.py" for i in range(26))
    core, files = _terms(f"deploy {words} {names}")
    assert (len(core), len(files)) == (H.TOOL_RECALL_MAX_TERMS, H.TOOL_RECALL_MAX_FILES)


@pytest.mark.parametrize("tool, key, path, words, files, context", [
    ("Edit", "file_path", "/home/work/lab/skillmem/hooks.py", [], ["hooks.py"], ["edit"]),
    ("Write", "file_path", "C:\\Users\\dev\\shop\\README.md", [], ["README.md"], ["write"]),
    ("NotebookEdit", "notebook_path", "/work/analysis.ipynb", [], ["analysis.ipynb"],
     ["notebook", "edit"]),
    # as a word `claude` is noise; as a file name it is the file
    ("Edit", "file_path", "/srv/shop/CLAUDE.md", [], ["CLAUDE.md"], ["edit"]),
    # files known by a name without an extension
    ("Edit", "file_path", "/srv/shop/Dockerfile", [], ["Dockerfile"], ["edit"]),
    ("Write", "file_path", "/srv/shop/.gitignore", [], [".gitignore"], ["write"]),
    # any other is one word, and one word recalls nothing
    ("Write", "file_path", "/srv/shop/bin/deploy", ["deploy"], [], ["write"]),
    ("Edit", "file_path", "/srv/nginx/a.py", [], [], []),
    ("Edit", "file_path", "/srv/app/db.py", [], ["db.py"], ["edit"]),
    ("Edit", "file_path", "/srv/app/go.mod", [], ["go.mod"], ["edit"]),
    # a file tool's path is no pattern
    ("Edit", "file_path", "/srv/app/blog/[slug].tsx", [], ["[slug].tsx"], ["edit"]),
    ("Edit", "file_path", "/srv/nginx/tmp", [], [], []),
])
def test_a_file_call_keeps_the_file_name_and_the_operation(tool, key, path, words, files,
                                                           context):
    terms = H._tool_terms(tool, {key: path})
    assert (terms.core, terms.files, terms.context) == (words, files, context)


def test_a_tool_without_recall_has_no_terms():
    assert H._tool_terms("Read", {"file_path": "/srv/nginx.conf"}) is None


# --------------------------------------------------------------------------- #
# the hook: silent without terms, silent on a weak match
# --------------------------------------------------------------------------- #

def test_a_directory_on_the_way_is_not_a_match(db, log):
    """`skill-lab-layout` names `lab` and `venv`; the path used to recall it."""
    assert _bash(db, "cd /home/work/lab && ls -la venv/") == ""
    assert _bash(db, "/home/work/lab/venv/bin/python -V") == ""
    first, second = _events(log)
    assert (first["status"], first["reason"]) == ("skip", "skip:no-useful-terms")
    assert (second["status"], second["reason"]) == ("skip", "skip:no-useful-terms")


def test_one_shared_word_is_not_a_match(db, log):
    """Four terms, one of them in a record: the OR search returned the record."""
    assert _bash(db, "apt install nginx certbot") == ""
    (ev,) = _events(log)
    assert ev["status"] == "empty"
    assert (ev["terms"], ev["files"], ev["best"], ev["relevant"]) == (4, 0, 0.25, 0)


def test_one_word_of_two_is_not_a_match(db, log):
    assert _bash(db, "git status") == ""            # `feedback-git-push` has only `git`
    (ev,) = _events(log)
    assert (ev["status"], ev["terms"], ev["best"], ev["relevant"]) == ("empty", 2, 0.5, 0)


def test_a_call_that_is_one_word_recalls_nothing(db, log):
    """One word is in too many records to say which of them the call needs."""
    assert _bash(db, "nginx -t") == ""
    assert _hook(db, "tool-recall", {"session_id": "s1", "tool_name": "Edit",
                                     "tool_input": {"file_path": "/srv/nginx"}}) == ""
    assert [(ev["status"], ev["terms"], ev["best"], ev["relevant"]) for ev in _events(log)] == [
        ("empty", 1, 1.0, 0)] * 2


def test_a_chain_is_matched_command_by_command(db, log):
    """The share is of one command's words: three commands in a line must not
    ask a rule about one of them to hold the words of the other two."""
    out = _bash(db, 'git add -A && git commit -m "wip" && git push')
    assert "feedback-git-push" in out
    assert _events(log)[-1]["best"] == 1.0
    # and one word from each of two commands is not two words of a command
    assert _bash(db, "git status && docker push shop", session="s2") == ""
    assert _bash(db, "nginx -t; make reload", session="s3") == ""
    # the command a shell is handed is a command of its own
    assert "skill-nginx-reload" in _bash(
        db, "ssh deploy@10.0.0.5 'sudo systemctl reload nginx'", session="s4")


def test_a_word_is_not_the_words_that_begin_with_it(db, log):
    """Search matches by prefix, which suits ranking; `push` is not `pushd`,
    `git` is not `github`."""
    conn = S.connect(db)
    _put(conn, "skill-github-pushd", "pushd on github runners", "github runners lack pushd")
    conn.commit()
    assert {r["slug"] for r in S.search(conn, "git push", kind="skill")} == {"skill-github-pushd"}
    conn.close()
    out = _bash(db, "git push")
    assert "feedback-git-push" in out and "skill-github-pushd" not in out


def test_what_passes_the_match_is_what_the_ranking_can_find(db):
    """A record let through on a form of a word the search cannot find would
    be counted as relevant and never shown."""
    conn = S.connect(db)
    _put(conn, "skill-compound", "Reports", "see skies_report and dying_report")
    _put(conn, "skill-bots", "Restarting", "run restart_bots.sh, check stale_bots after")
    conn.commit()
    conn.close()
    assert _bash(db, "skies dying") == ""
    assert "skill-bots" in _bash(db, "restart stale bots")


def test_a_call_that_matches_is_given_the_record(db, log):
    out = _bash(db, "git push origin fix/0.14")
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert "feedback-git-push" in ctx and "skill-nginx-reload" not in ctx
    (ev,) = _events(log)
    assert (ev["status"], ev["slugs"], ev["terms"], ev["best"]) == (
        "ok", ["feedback-git-push"], 3, 1.0)


def test_only_the_records_that_matched_are_shown(db):
    """The ranking still is an OR: a record with one word must not ride along."""
    conn = S.connect(db)
    _put(conn, "skill-nginx-logs", "Where nginx logs go", "nginx writes to /var/log/nginx")
    conn.commit()
    assert "skill-nginx-logs" in {
        r["slug"] for r in S.search(conn, "systemctl reload nginx", kind="skill")}
    conn.close()
    ctx = json.loads(_bash(db, "sudo systemctl reload nginx"))[
        "hookSpecificOutput"]["additionalContext"]
    assert "skill-nginx-reload" in ctx and "skill-nginx-logs" not in ctx
    assert "skill-hooks-watchdog" not in ctx and "feedback-git-push" not in ctx


def test_an_edited_file_recalls_by_its_whole_name_not_its_directories(db, log):
    conn = S.connect(db)
    _put(conn, "skill-git-hooks", "Git hooks", "the hooks of git live in .git/hooks; no py there")
    conn.commit()
    conn.close()
    edit = {"session_id": "s1", "tool_name": "Edit"}
    out = _hook(db, "tool-recall", {**edit, "tool_input": {
        "file_path": "/home/work/lab/skillmem/hooks.py"}})
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert "skill-hooks-watchdog" in ctx
    assert "skill-lab-layout" not in ctx        # the directories
    assert "skill-git-hooks" not in ctx         # `hooks`, but not `hooks.py`
    assert _hook(db, "tool-recall", {**edit, "tool_input": {
        "file_path": "/home/work/lab/venv/pyvenv.cfg"}}) == ""
    assert _hook(db, "tool-recall", {**edit, "tool_input": {
        "file_path": "/home/work/lab/venv/a.py"}}) == ""
    assert [ev["status"] for ev in _events(log)] == ["ok", "empty", "skip"]
    assert [ev.get("files") for ev in _events(log)] == [1, 1, None]


def test_a_file_name_is_matched_whole(db):
    """The index holds words: `hooks py` and `hooks.py.bak` have the same two."""
    conn = S.connect(db)
    _put(conn, "skill-backup", "Backups", "restore from hooks.py.bak when the copy is newer")
    _put(conn, "skill-words", "Languages", "git hooks: py or sh, both are fine")
    _put(conn, "skill-other", "Another file", "my_hooks.py and hooks.pyc are not it")
    _put(conn, "skill-docker", "Images", "The Dockerfile pins its base image.")
    S.upsert(conn, S.MemoryItem(slug="skill-tagged", kind="skill", title="Arming",
                                body="keep it armed", tags=["hooks.py"]))
    conn.execute("UPDATE memory_items SET strength = 0.9 WHERE slug = 'skill-tagged'")
    conn.commit()
    conn.close()

    def edit(path: str) -> str:
        return _hook(db, "tool-recall", {"session_id": path, "tool_name": "Edit",
                                         "tool_input": {"file_path": path}})

    out = edit("/srv/HOOKS.py")
    assert "skill-hooks-watchdog" in out and "skill-tagged" in out
    assert not any(s in out for s in ("skill-backup", "skill-words", "skill-other"))
    assert "skill-docker" in edit("/srv/shop/Dockerfile")
    assert edit("/srv/shop/Dockerfile.prod") == ""


def test_a_file_name_is_looked_for_in_the_whole_of_a_long_record(db):
    """A long body is kept in a file and the row holds its head: the name is
    checked against the file, and a title is checked as any title."""
    filler = "lorem ipsum dolor sit amet " * 1500
    conn = S.connect(db)
    _put(conn, "skill-long-bak", "Restore hooks.py.bak", filler)
    _put(conn, "skill-long-tail", "Arming, at length", filler + " and so in hooks.py too")
    conn.commit()
    assert S.get(conn, "skill-long-tail").body_path
    assert "hooks.py" not in S.get(conn, "skill-long-tail").body
    conn.close()
    out = _hook(db, "tool-recall", {"session_id": "s1", "tool_name": "Edit",
                                    "tool_input": {"file_path": "/srv/hooks.py"}})
    assert "skill-long-tail" in out and "skill-long-bak" not in out


def test_a_file_name_made_of_noise_words_is_still_a_name(db):
    """`claude` is a stopword and `test` is the shell's; `CLAUDE.md` is a file."""
    conn = S.connect(db)
    _put(conn, "feedback-claude-md", "Keep the project rules short",
         "CLAUDE.md stays under a page; details go to docs.", kind="feedback")
    conn.commit()
    conn.close()
    out = _hook(db, "tool-recall", {"session_id": "s1", "tool_name": "Write",
                                    "tool_input": {"file_path": "/srv/shop/CLAUDE.md"}})
    assert "feedback-claude-md" in out
    assert _bash(db, "claude --version") == ""


def test_a_file_named_in_a_command_is_enough_whatever_the_words(db, log):
    out = _bash(db, "scp skillmem/hooks.py backup storage mirror",
                env={"SKILLMEM_TOOL_RECALL_MIN_MATCH": "1"})
    assert "skill-hooks-watchdog" in out
    (ev,) = _events(log)
    assert (ev["terms"], ev["files"], ev["named"], ev["best"], ev["relevant"]) == (4, 1, 1, 0.0, 1)


def test_the_log_has_numbers_not_the_command(db, log):
    _bash(db, "git push origin secretbranch --token hunter2")
    text = log.read_text(encoding="utf-8")
    assert "secretbranch" not in text and "hunter2" not in text and "origin" not in text


# --------------------------------------------------------------------------- #
# the threshold is a setting
# --------------------------------------------------------------------------- #

def test_the_threshold_is_configurable(db, log):
    weak = "apt install nginx certbot"
    assert _bash(db, weak) == ""
    out = _bash(db, weak, env={"SKILLMEM_TOOL_RECALL_MIN_MATCH": "0"})     # any one term
    assert "skill-nginx-reload" in out
    half = "git push staging now"                       # two of four
    assert _bash(db, half, session="s2") == ""
    assert "feedback-git-push" in _bash(db, half, session="s3",
                                        env={"SKILLMEM_TOOL_RECALL_MIN_MATCH": "0.5"})
    most = "git push staging"                           # two of three
    assert "feedback-git-push" in _bash(db, most, session="s4")
    assert _bash(db, most, session="s5", env={"SKILLMEM_TOOL_RECALL_MIN_MATCH": "1"}) == ""
    assert "feedback-git-push" in _bash(db, "git push origin", session="s6",
                                        env={"SKILLMEM_TOOL_RECALL_MIN_MATCH": "1.0"})
    assert [ev["min_match"] for ev in _events(log)] == [0.6, 0.0, 0.6, 0.5, 0.6, 1.0, 1.0]


def test_a_low_threshold_still_asks_for_two_words(db):
    env = {"SKILLMEM_TOOL_RECALL_MIN_MATCH": "0.1"}
    assert _bash(db, "apt install nginx certbot", env=env) == ""
    assert "skill-nginx-reload" in _bash(db, "apt install nginx reload certbot python3-certbot",
                                         env=env)


@pytest.mark.parametrize("value", ["", "lots", "nan", "-1", "1.5", "inf"])
def test_a_threshold_that_is_no_share_is_the_default(db, log, value):
    assert _bash(db, "apt install nginx certbot",
                 env={"SKILLMEM_TOOL_RECALL_MIN_MATCH": value}) == ""
    assert _events(log)[-1]["min_match"] == H.TOOL_RECALL_MIN_MATCH == 0.6


# --------------------------------------------------------------------------- #
# one record, so many times a session
# --------------------------------------------------------------------------- #

PUSH = "git push origin main"
NEXT_PROMPT = {"prompt": "zzzzqqq xxxyyy wwwvvv"}      # recalls nothing, starts a new turn


def test_a_record_is_shown_a_limited_number_of_times_a_session(db, log):
    """The seen ledger starts over with every prompt, so a record came back
    once per prompt for as long as the session lasted."""
    assert H.TOOL_RECALL_SESSION_LIMIT == 2
    shown = []
    for _ in range(4):
        shown.append("feedback-git-push" in _bash(db, PUSH))
        assert _bash(db, PUSH) == ""                 # within a turn: once, as before
        _hook(db, "auto-recall", {"session_id": "s1", **NEXT_PROMPT})
    assert shown == [True, True, False, False]
    held = [ev for ev in _events(log) if ev["hook"] == "tool-recall" and ev.get("held")]
    assert held and all(ev["status"] == "empty" and ev["relevant"] == 1 for ev in held)
    # another session has its own count
    assert "feedback-git-push" in _bash(db, PUSH, session="s2")


def test_the_session_limit_is_configurable(db):
    env = {"SKILLMEM_TOOL_RECALL_SESSION_LIMIT": "1"}
    assert "feedback-git-push" in _bash(db, PUSH, env=env)
    _hook(db, "auto-recall", {"session_id": "s1", **NEXT_PROMPT})
    assert _bash(db, PUSH, env=env) == ""
    assert "feedback-git-push" in _bash(db, PUSH, env={"SKILLMEM_TOOL_RECALL_SESSION_LIMIT": "3"})


@pytest.mark.parametrize("value, times", [("", 2), ("many", 2), ("2.5", 2),
                                          ("0", 1), ("-3", 1), ("100000", 5)])
def test_a_session_limit_that_is_no_count(db, value, times):
    """Not a number: the default. Out of range: the nearest end, 1 or 1000;
    recall is never switched off by it."""
    env = {"SKILLMEM_TOOL_RECALL_SESSION_LIMIT": value}
    shown = []
    for _ in range(5):
        shown.append("feedback-git-push" in _bash(db, PUSH, env=env))
        _hook(db, "auto-recall", {"session_id": "s1", **NEXT_PROMPT})
    assert shown == [True] * times + [False] * (5 - times)


def test_the_session_limit_has_an_upper_end(monkeypatch):
    monkeypatch.setenv("SKILLMEM_TOOL_RECALL_SESSION_LIMIT", "100000")
    assert H._env_int("SKILLMEM_TOOL_RECALL_SESSION_LIMIT", 2, 1, 1000) == 1000


def test_what_auto_recall_showed_counts_towards_the_limit(db):
    ask = {"session_id": "s1", "prompt": "can I git push this to origin now?"}
    for _ in range(2):
        assert "feedback-git-push" in _hook(db, "auto-recall", ask)
    _hook(db, "auto-recall", {"session_id": "s1", **NEXT_PROMPT})
    assert _bash(db, PUSH) == ""
    # auto-recall itself is not limited
    assert "feedback-git-push" in _hook(db, "auto-recall", ask)


def test_a_held_record_does_not_hide_the_others(db):
    conn = S.connect(db)
    _put(conn, "feedback-push-tags", "Push tags separately",
         "git push origin never carries tags: push them one by one.", kind="feedback")
    conn.commit()
    conn.close()
    H._append_shown("s1", ["feedback-git-push"] * 2)
    out = _bash(db, PUSH)
    assert "feedback-push-tags" in out and "feedback-git-push" not in out


def test_the_count_is_a_file_kept_by_session_id(db):
    """So a resumed session that keeps its id continues the count."""
    _bash(db, PUSH)
    assert H._shown_counts("s1") == {"feedback-git-push": 1}
    assert H._shown_file("s1").parent == H._state_dir() / "shown"
    assert H._shown_counts("s-other") == {}


def test_without_a_session_id_nothing_is_counted_or_held(db):
    call = {"tool_name": "Bash", "tool_input": {"command": PUSH}}
    for _ in range(3):
        assert "feedback-git-push" in _hook(db, "tool-recall", call)
        H._dedup_file("").write_text("", encoding="utf-8")     # a new turn
    assert not H._shown_file("").exists() and H._shown_counts("") == {}


def test_a_damaged_line_in_the_count_is_skipped(db):
    H._append_shown("s1", ["feedback-git-push"])
    with H._shown_file("s1").open("a", encoding="utf-8") as fh:
        fh.write('not json\n["a", "list"]\n\n')
    H._append_shown("s1", ["feedback-git-push"])
    assert H._shown_counts("s1") == {"feedback-git-push": 2}
    assert _bash(db, PUSH) == ""


def test_old_session_counts_are_pruned_with_the_seen_ledgers(db):
    H._append_shown("s-old", ["x"])
    H._append_shown("s-new", ["x"])
    old = H._shown_file("s-old")
    os.utime(old, (time.time() - 8 * 86_400,) * 2)
    H._prune_dedup_files()
    assert not old.exists() and H._shown_file("s-new").exists()


# --------------------------------------------------------------------------- #
# storage: which rows hold a term
# --------------------------------------------------------------------------- #

def test_rows_holding_a_word_or_a_whole_name(db):
    conn = S.connect(db)
    _put(conn, "note-nginx", "nginx reload notes", "reload nginx", kind="note")
    _put(conn, "skill-gone", "nginx reload, deleted", "reload nginx")
    _put(conn, "skill-archived", "nginx reload, archived", "reload nginx")
    _put(conn, "skill-bots", "Restarting", "run restart_bots.sh; never reloaded by hand")
    conn.commit()
    S.soft_delete(conn, "skill-gone", "test")
    conn.execute("UPDATE memory_items SET lifecycle = 'archived' WHERE slug = 'skill-archived'")
    conn.commit()
    kinds = ("feedback", "skill")

    def holding(text, **kw):
        return S.rows_holding(conn, text, kinds=kw.pop("kinds", kinds), **kw)

    assert holding("nginx") == holding("NGINX") == {"skill-nginx-reload"}
    assert holding("nginx", kinds=("note",)) == {"note-nginx"}
    assert holding("nginx", kinds=()) == set()
    # by stem, both ways; not by prefix
    assert holding("reloading") == {"skill-nginx-reload", "skill-bots"}
    assert holding("ngin") == holding("watch") == set()
    # the index stems `restart_bots` as one word: its parts are found as written
    assert holding("restart") == holding("bots") == {"skill-bots"}
    # a whole name
    assert holding("hooks.py", phrase=True) == {"skill-hooks-watchdog"}
    assert holding("restart_bots.sh", phrase=True) == {"skill-bots"}
    assert holding("watchdog.py", phrase=True) == holding("py.hooks", phrase=True) == set()
    for nothing in ("", "a", '"', "*", "_", '" OR "nginx'):
        assert holding(nothing) == holding(nothing, phrase=True) == set()
    conn.close()


def test_a_failed_term_count_is_a_failed_hook_not_an_empty_one(db, log, monkeypatch):
    def broken(*a, **kw):
        raise S.sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(S, "rows_holding", broken)
    assert _bash(db, PUSH) == ""
    (ev,) = _events(log)
    assert (ev["status"], ev["reason"]) == ("failed", "error search DatabaseError")
