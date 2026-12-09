# Chrome over CDP (`chrome-local`)

`browser.engine: chrome-local` renders pages using the **host's real desktop
Chrome** instead of a headless browser inside the container. It exists for
anti-bot systems that block every headless browser (notably Google's "our
systems have detected unusual traffic from your computer network" challenge)
while passing a real desktop Chrome with a warm user profile.

Observed behavior: headless engines (scrapling, playwright, patchright) hit
the Google challenge consistently under volume, while the same queries
through a real desktop Chrome returned full organic results. Enabling IPv6
on the Docker network did not help: the block is fingerprint-based, not
address-based.

## Architecture

```
Forage container                 Host (same machine)
+----------------------+         +------------------------------+
| BrowserPool          |  TCP    | chrome-cdp-relay (socat)     |
| engine=chrome-local  +-------->| 172.20.0.1:9222 ----------->| 127.0.0.1:9222
| cdp_url=http://...   |  CDP    | (Docker gateway)             | Chrome (own
+----------------------+         +------------------------------+  profile)
```

The Chrome process answering on `127.0.0.1:9222` should run as its own
service with its **own profile**, separate from your everyday desktop
Chrome, so Forage never touches your normal sessions. How you run that
service (a systemd unit launching Chrome with `--remote-debugging-port=9222`
and a dedicated `--user-data-dir`, for example) is up to your host; the relay
below is the part Forage depends on.

## Host setup (one-time)

1. Install `socat`:

   ```bash
   sudo apt-get install -y socat
   ```

2. Create the relay service so the container can reach the Chrome CDP (which
   by design listens only on `127.0.0.1`):

   ```bash
   sudo tee /etc/systemd/system/chrome-cdp-relay.service > /dev/null <<'EOF'
   [Unit]
   Description=Forward Docker gateway 172.20.0.1:9222 to local Chrome CDP 127.0.0.1:9222
   After=docker.service
   Wants=docker.service

   [Service]
   ExecStart=/usr/bin/socat TCP-LISTEN:9222,bind=172.20.0.1,reuseaddr,fork TCP:127.0.0.1:9222
   Restart=always
   RestartSec=5

   [Install]
   WantedBy=multi-user.target
   EOF
   sudo systemctl daemon-reload
   sudo systemctl enable --now chrome-cdp-relay.service
   ```

3. Confirm reachability from inside the container:

   ```bash
   docker exec forage python3 -c \
     "import urllib.request, json; print(json.load(urllib.request.urlopen('http://172.20.0.1:9222/json/version'))['Browser'])"
   ```

## Config

```yaml
browser:
  engine: chrome-local
  cdp_url: "http://172.20.0.1:9222"
```

Notes:

- For the **extract** browser, `engine: chrome-local` renders through the
  host Chrome via CDP.
- For the **search** browser, CDP engines are not per-search fallback entries.
  The search browser connects as a whole when `browser.search.cdp_url` (or
  `browser.cdp_url` as fallback) is set, and CDP wins over `local`. Per-search
  chains in `browser.search_engine_overrides` honor only
  `playwright`/`patchright`, because those are the engines that can be
  launched per search; chains mentioning other engines drop those entries
  with a warning.
- Concurrency is capped by the same pool semaphore (`browser.max_instances`);
  each call opens a page on the shared Chrome.

## Behavior and pitfalls

- **Dispatch matters.** `chrome-local` (and `obscura`) must route into the CDP
  render path. Falling into the vanilla Playwright path would create a fresh
  incognito context plus a stealth script, which is exactly the automation
  fingerprint anti-bot systems detect.
- **Never inject the stealth script into a real Chrome.** Overriding
  `navigator.webdriver` and friends in a genuine Chrome is itself a tell (a
  real Chrome reports `webdriver: false` natively). Stealth is for the
  browsers Forage launches, not for one it merely connects to.
- **Use the browser's existing default context**, not a new one. A new
  context is an incognito profile with no cookies and no history: a fresh
  visitor with no trust. The default context carries the real profile.
- **Never close the shared default context.** Close only the page created for
  the render.
- **Wait a fixed ~3 s after `domcontentloaded`** on this engine instead of
  `networkidle`: a challenge page settles to networkidle instantly, so that
  wait returns before the real page is confirmed.
- **The relay binds only to the Docker gateway** (for example
  `172.20.0.1`), so the Chrome CDP is never exposed to the public network. If
  your Compose network changes subnet, update the relay `ExecStart`.
