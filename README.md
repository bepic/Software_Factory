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

## Run

`factory run --config factory.toml` does every queued job, then stops. If it is
killed, run it again and it carries on. The settings are described in
`src/factory/config.py`. There is no example file yet, because the real agents
arrive in the next slice.

## Test

```sh
uv run pytest -n auto
uv run ruff check && uv run ruff format --check
```

The tests use their own Postgres server from `compose.yaml`, so they never touch
the real ledger. Set `FACTORY_TEST_ADMIN_URL` to use a different server.
