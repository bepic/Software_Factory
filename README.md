# Software factory

The design is in [docs/v1.md](docs/v1.md). The code rules are in
[STANDARDS.md](STANDARDS.md).

## Set up

You need Docker, or [Colima](https://colima.run) with `docker` and
`docker-compose`. Everything else is in the container. Give Docker at least 4 GB
of memory. It doesn't need to share any of your folders.

```sh
passwords=../software-factory.env
cp .env.example $passwords && chmod 600 $passwords
for login in admin owner runner agent; do   # a separate password for each
  sed -i.bak "s/change-me-$login/$(openssl rand -hex 16)/g" $passwords
done
rm $passwords.bak
./factory start      # builds the container, then starts the ledger and the page
./factory migrate
```

Run `./factory start` and `./factory migrate` again after you update this folder.
`./factory stop` stops everything and keeps the data.

Add yourself and a workstream, which is what costs are counted towards:

```sh
./factory register person "Your name"
./factory register workstream "Factory"
```

### Sign in the agents

Put these three in `../software-factory.env`:

- `CLAUDE_CODE_OAUTH_TOKEN`: run `claude setup-token` and copy the token. It uses
  your Claude plan and lasts a year.
- `OPENCODE_AUTH_CONTENT`: run `opencode auth login` and choose GitHub Copilot.
  Then copy the contents of `~/.local/share/opencode/auth.json` onto one line,
  between single quotes. Leave out any other provider it lists.
- `GH_TOKEN`: create a
  [fine-grained token](https://github.com/settings/personal-access-tokens/new) for
  this repository only. Allow it to read and write Contents and Pull requests, and
  to read Actions.

### What the agents can reach

Agents, and the code they write, run in the `runner` container as a user with few
rights. They can change the files of the story they work on and read the project.
They get what they need from the ledger with their task. They can use the internet.
Each one also gets the sign-in of the tool it runs in, so code that the test writer
or the lead starts could read your Claude token.

They can't reach your computer's files, programs on it or on your local network,
any login to the ledger, or `GH_TOKEN`. The owner's commands run in a
container of their own. `./factory check-wall` tries these as an agent and says
what it could reach.

## Run

```sh
./factory plan "Factory"         # talk to the planner
./factory run                    # do every queued job, then stop
./factory check-work             # say whether a run would find work
./factory approve p12            # items are on the status page
./factory row p12 p13 p14        # approve several stories, built in this order
./factory decline j7 "Too slow"
./factory change j7 "Shorter names"  # only for a question about size
./factory status                 # mark everything on the page as seen
./factory forget-repo "Garden"   # let a project use another repo
```

A change keeps a large story as one, and the lead makes it before the review. A
note with `approve` is only a remark.

A row doesn't stop for demos. Each story goes into main once it is reviewed and
GitHub's tests pass. A question still stops the row until you answer it, and so does a
blocked step.

When every story of a row has finished or ended, a card on the status page asks for
your final yes. It names the merged stories, what to check for each, and one version
to try. If something is wrong, say "not yet" with
`./factory decline r212 "what is wrong"`. That keeps your note, and the row stays open.

- Nobody updates this folder on the Mac while a row is open.
- Approve no other stories while a row is being built.
- After your yes, update to exactly the version named.
- After "not yet", ask the planner for a fix. A fix is a normal story with its own
  approval and demo. It may change any locked test, and the reviewer checks that.
- Taking a story out is done by hand, with a pull request that reverses it. The page
  doesn't notice this, so wait for the next card.
- The finished row gets no separate test of the whole.

The status page is at <http://127.0.0.1:8300>, on your computer only. It is written
again after every step. At the top, it shows how full your Claude allowance was at
the newest report.

If `./factory run` is killed, run it again and it carries on. The interrupted work
of the test writer and the lead is kept. At a Claude limit, the factory stops, and
`./factory check-work` says until when it waits. After that, `./factory run` goes on
with the same files.

The agents, their models and their limits are in `factory.toml`, and their
instructions are in `agents/`.

### Add a second project

Each project has its own repo, and the factory works in it without touching another.
First bring its repo to what
[the factory needs](#what-a-projects-repo-needs). Then create a
[fine-grained token](https://github.com/settings/personal-access-tokens/new) for that
repo only, with the same rights as the factory's own token, and run:

```sh
./factory add-project "Garden"                # asks for the address and the token
./factory --project "Garden" plan "Garden"    # talk to the planner about it
./factory run                                 # every project, one after the other
./factory --project "Garden" run              # only this one
```

Approving works as before, because the numbers on the status page count for all
projects. `./factory run` goes on with the next project if one fails or its repo isn't
ready.

The project gets a folder in `../software-factory-projects/`. It holds two files:

- `project.env` has the address and the token. Agents never see it.
- `project.toml` says how the factory works on the project. Change it if the project
  needs other commands, or other files that agents may change.

`project.toml` starts like this. It needs all of these lines, and no others are allowed:

```toml
project = "Garden"
uncounted_files = ["uv.lock", "tests/*"]

[commands]
install = ["uv", "sync", "--quiet"]
test = ["uv", "run", "pytest", "-n", "auto", "-c", "pytest.ini", "--junitxml={report}"]
lint = ["uv", "run", "ruff", "check", "--config", "ruff.toml"]
check_format = ["uv", "run", "ruff", "format", "--check", "--config", "ruff.toml"]

[agents.test_writer]
can_change = ["tests/acceptance/*"]
cannot_change = []

[agents.lead]
can_change = ["src/*", "tests/*", "docs/*", "README.md", "pyproject.toml", "uv.lock"]
cannot_change = []
```

`cannot_change` is added to the one in `factory.toml`. The other values replace those
in `factory.toml`, and all other settings come from there. Agents can read this file,
so never put an address or a token in it.

### What a project's repo needs

The factory checks the newest main before any agent starts. It can't add anything
itself, so add these to main before you add a project:

- a test that passes, in a file in `tests/` with a name like `test_start.py`
- a file in `.github/workflows/` that runs the tests on `pull_request`
- the folders `src/` and `docs/`
- the files `STANDARDS.md`, `pyproject.toml`, `uv.lock`, `ruff.toml` and `pytest.ini`
- a `.gitignore` with the line `__pycache__/`

If something is missing, the command says what. After `./factory run`, it also stands
under "Blocked" on the status page. Add it, then start `./factory run` again. You don't
have to approve anything again.

### Hidden examples

Give each epic three example outcomes. They stay out of the status page and out
of what the other agents are given.

```sh
./factory add-example "Epic name" "What should happen"
./factory check-examples "Epic name"  # writes the tests
./factory show e3  # read one yourself
./factory approve e3
./factory check-examples "Epic name"  # runs them
```

## Test

```sh
docker run --detach --name test-ledger --env POSTGRES_PASSWORD=test \
    --publish 127.0.0.1:5434:5432 postgres:16
uv run pytest -n auto
uv run ruff check && uv run ruff format --check
```

The tests use a Postgres server of their own, so they never touch the real
ledger. Set `FACTORY_TEST_ADMIN_URL` to use a different server.
