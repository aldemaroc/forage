# Releases

Cutting a release is one command, after the version bump:

```bash
# 1. bump app/__init__.py and add the CHANGELOG entry, then commit
# 2. tag and push
git tag -a v1.4.0 -m "Forage 1.4.0"
git push origin v1.4.0
```

The tag is the single source of truth. `.github/workflows/release.yml` runs
on every `v*` tag push and refuses to build when the tag does not match
`app/__init__.py`.

## What the workflow publishes

1. **Tests first.** The release job (`needs: test`) runs the Python suite,
   lint and compile checks before building anything. A red suite means no
   image and no release.
2. **Boot gate.** The image is built locally (`load: true`, no push), started
   with `init`, and must answer `GET /health` and `POST /mcp` (`initialize`).
   Only then is it pushed; an image that cannot boot never reaches GHCR.
3. **Container image** to `ghcr.io/<owner>/forage` (`linux/amd64` today; add
   `linux/arm64` to `PLATFORMS` in the workflow to publish a multi-arch
   manifest). Tags published:
   - `latest` (stable tags only; pre-releases never become `latest`)
   - the moving major tag (`1`) and major.minor tag (`1.4`)
   - the exact version (`1.4.0`) for pinning
4. **GitHub Release** with generated notes, the image reference, an
   ephemeral `docker run` smoke command, and the files a client actually
   needs at that version: `config.example.yaml`, `env.example` (the repo's
   `.env.example`, attached without the leading dot) and `docker-compose.yml`.
   Downloading them from the release is how you get a compose and a config
   that match the image, without cloning the repo.
5. **`forage-mcp` binaries** (job `mcp-binaries`, after the release exists):
   static builds with `CGO_ENABLED=0` for Linux and Windows on amd64 and
   arm64 (`forage-mcp-linux-amd64`, `forage-mcp-linux-arm64`,
   `forage-mcp-windows-amd64.exe`, `forage-mcp-windows-arm64.exe`), stamped
   with the release version via `-ldflags "-X main.version=..."`, plus
   `SHA256SUMS.txt`. All five files are attached to the same GitHub Release.

The Docker image does not contain the stdio binary (the MCP endpoint ships
inside it; the binary is a release asset for local-process clients).

## Versioning

Semantic versioning. `CHANGELOG.md` follows Keep a Changelog; add entries
under `[Unreleased]` as changes land, and move them under the new version
heading (with the date) at release time.

## First-release note

GHCR creates the package private on the first push. Set it to public in the
repository's *Packages* settings so anonymous `docker pull` works.
