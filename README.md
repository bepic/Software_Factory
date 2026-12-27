# Software factory

The design is in [docs/v1.md](docs/v1.md). The code rules are in
[STANDARDS.md](STANDARDS.md).

## Set up

You need Docker and [uv](https://docs.astral.sh/uv/).

```sh
passwords=../software-factory.env
cp .env.example $passwords && chmod 600 $passwords
for login in admin owner runner agent; do   # a separate password for each
  sed -i.bak "s/change-me-$login/$(openssl rand -hex 16)/g" $passwords
done
rm $passwords.bak
docker compose --env-file ../software-factory.env up -d --wait
alias factory="uv run --env-file ../software-factory.env factory"
factory migrate
```

The passwords stay outside this folder because agents can read what is in it, and
the owner's password approves work. The factory won't start an agent if it finds
them here.

Put the `alias` line in your shell's startup file to keep it, and run `factory`
from this folder. Without the alias, `factory` may start another program of that
name. `type factory` shows which one you get.

Add yourself and a workstream, which is what costs are counted towards:

```sh
factory register person "Your name"
factory register workstream "Factory"
```

The agents run in [Claude Code](https://code.claude.com/docs) and
[opencode](https://opencode.ai/docs), and pull requests go through the
[GitHub command line](https://cli.github.com). Install all three, then sign in
once with `claude`, `opencode auth login` and `gh auth login`.

## Run

```sh
factory plan "Factory"  # talk to the planner
factory run  # do every queued job, then stop
```

```sh
factory status  # open the status page
factory approve p12  # items are on the page
factory decline j7 "Too slow"
```

The page is written again after every step, to the `status_page` path in
`factory.toml`. Reload it to see progress. `factory status` also marks
everything on it as seen.

If `factory run` is killed, run it again and it carries on. The agents, their
models and their limits are in `factory.toml`, and their instructions are in
`agents/`.

### Hidden examples

Give each epic three example outcomes. They stay out of the status page and out
of what the other agents are given.

```sh
factory add-example "Epic name" "What should happen"
factory check-examples "Epic name"  # writes the tests
factory show e3  # read one yourself
factory approve e3
factory check-examples "Epic name"  # runs them
```

## Test

```sh
uv run pytest -n auto
uv run ruff check && uv run ruff format --check
```

The tests use their own Postgres server from `compose.yaml`, so they never touch
the real ledger. Set `FACTORY_TEST_ADMIN_URL` to use a different server.
