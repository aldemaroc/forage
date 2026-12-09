# Configuration

All behavior is configured in `config.yaml`, bind-mounted read-only into the
container at `/etc/forage/config.yaml`. Secrets never go in the YAML file;
they come from environment variables.

## Resolution order

1. Built-in defaults (in `app/config.py`).
2. The YAML file (`FORAGE_CONFIG` env var, default `/etc/forage/config.yaml`).
   The file deep-merges over the defaults, so a partial file is fine.
3. Environment variables, for secrets and a few operational knobs (see the
   table in [Auth and metrics](auth-metrics.md)).

If the file does not exist, the built-in defaults are used and the path is
logged. A malformed file, a non-map root, or an invalid value fails the load
with an error naming the key.

## Applying changes

Restart the container after editing `config.yaml`:

```bash
docker compose restart
```

There is no hot reload by design: the config decides which processes (browser
pools, display) start, and a restart is the safe way to apply it.

One Docker caveat: editing `config.yaml` in place can swap the file's inode,
and a file bind mount keeps pointing at the old inode. If a restart does not
pick up your edit, recreate the container (`docker compose up -d`) and check
that the file you edited is the one mounted.

## The commented example

`config.example.yaml` in the repository root is the file to copy. It sets
working values (including a set of `extract.domain_overrides` tuned per site)
and comments every key. Two values there differ from the built-in defaults,
deliberately:

- `cache.extract.enabled: true` with `ttl: 60` in the example, while the
  built-in default is disabled with `ttl: 3600`. The example opts new
  instances into a short extract cache.
- `search.engines` is `[google, bing, duckduckgo]` in both.

## Pages

| Page | Keys |
|---|---|
| [server](server.md) | `server.host`, `server.port`, `server.workers`, `server.max_inflight`, `server.log_level`, `server.janitor_interval` |
| [cache](cache.md) | `cache.enabled`, `cache.max_entries`, `cache.sweep_interval`, `cache.search.*`, `cache.extract.*`, request log env vars |
| [search](search.md) | `search.provider`, `search.searxng_url`, `search.default_lang`, `search.engines`, `search.timeout`, `search.serp_timeout`, `search.resolve_*` |
| [extract](extract.md) | `extract.*` including `domain_overrides` |
| [browser](browser.md) | `browser.*` and `browser.search.*` |
| [auth-metrics](auth-metrics.md) | `auth.enabled`, `metrics.*`, and the full environment variable table |

## Keys and sections this version does not know

A `config.yaml` written for a newer image than the one running (or with a
typo) does not stop the service: the unknown key or section is ignored, the
built-in default applies, and the startup log names it.

```
Config key server.future_knob is not used by this version and was ignored ...
Config section 'old_section' is not used by this version and was ignored
```

Valid values are still validated: an unknown *key* is forgiven, a wrong
*value* for a known key is not. The warning is also the place to catch a
typo, since `prot: 3672` is a key the service never reads.

## Seeing the effective configuration

```bash
docker exec forage python -m app.config | head -n 20
# or against a file on the host
docker run --rm -v "$PWD/config.yaml:/etc/forage/config.yaml:ro" \
  ghcr.io/aldemaroc/forage:<version> python -m app.config
```

It prints the file merged over every built-in default, in YAML shape ready
to be copied, and lists what was ignored. It never writes to the file: the
mount is usually read-only, and rewriting would drop the comments that
explain each key.

## Retired keys

`server.reap_orphans` and `server.reap_interval` no longer exist (replaced by
the session janitor, see [server](server.md)). Config files that still set
them keep loading; both keys are ignored with a warning.
