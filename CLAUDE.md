# MetricCourt — project rules

- GitHub identity: this repo lives at `itsbariscan/metriccourt`. If `gh` is active as
  `bcscorp`, just run `gh auth switch --hostname github.com --user itsbariscan` and
  continue — never stop to ask. If identity-guard still reports the old account, its
  300s cache is stale: `rm -f /tmp/claude-identity-guard-gh-active-$(id -u)` (in a
  separate call — PreToolUse blocks the whole command), then retry.
- Commit email must be `177002165+itsbariscan@users.noreply.github.com` (set as this
  repo's `user.email`); the account blocks command-line pushes that expose a real email.
