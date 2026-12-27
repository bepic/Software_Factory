# Software factory

The design is in [docs/v1.md](docs/v1.md). The code rules are in
[STANDARDS.md](STANDARDS.md).

## Set up

You need Docker and [uv](https://docs.astral.sh/uv/).

```sh
cp .env.example .env          # then replace every password
docker compose up -d --wait
uv run --env-file .env factory migrate
```

Add yourself and a workstream, which is what costs are counted towards:

```sh
uv run --env-file .env factory register person "Your name"
uv run --env-file .env factory register workstream "Factory"
```

The agents run in [Claude Code](https://code.claude.com/docs) and
[opencode](https://opencode.ai/docs). Install both, then sign in once with
`claude` and `opencode auth login`.

## Run

```sh
uv run --env-file .env factory plan "Factory"   # talk to the planner
uv run --env-file .env factory run              # do every queued job, then stop
```

If `factory run` is killed, run it again and it carries on. The agents, their
models and their limits are in `factory.toml`, and their instructions are in
`agents/`.

## Test

```sh
uv run pytest -n auto
uv run ruff check && uv run ruff format --check
```

The tests use their own Postgres server from `compose.yaml`, so they never touch
the real ledger. Set `FACTORY_TEST_ADMIN_URL` to use a different server.
