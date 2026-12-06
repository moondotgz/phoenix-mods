# Security & privacy

## The certificate

mitmproxy decrypts traffic using its own certificate authority, created on first run in
`~/.mitmproxy/`. Anyone with `mitmproxy-ca.pem` (the private key) could impersonate websites to
whoever trusts that CA, so keep that folder private.

| OS | Who trusts the CA |
|---|---|
| Linux | **Only the Discord process** (via `SSL_CERT_FILE`). Nothing else on your system. |
| Windows / macOS | **Every program running as your user**, because Phoenix only accepts the OS trust store there. |

On Windows and macOS, **Settings → Remove certificate** takes it out again. To start over with a fresh
CA, delete `~/.mitmproxy/`, then launch and trust it again.

## What the proxy sees and keeps

- It decrypts only Discord hosts. Other traffic is tunneled untouched.
- It listens on `127.0.0.1` only.
- Logs (`mitmdump.log`, `launcher.log`) contain event counts and errors. They never contain
  message content, tokens or headers.
- **Stored on disk:** MessageLogger saves deleted messages and edit history (SQLite) and a
  cache of attachments you've viewed. RelationshipNotifier keeps a snapshot of friend, server and
  group names. All of it lives in your user's data folders. See the install guide for your OS.
- **Sent elsewhere:**
  - Translate sends message text to the provider you pick, only when enabled.
  - PauseInvitesForever makes one extra request to Discord with your own auth headers.
- macOS: the one-time proxy routing setup changes your network services' auto-proxy URL. It's
  restored by **Remove proxy routing**. Windows: the per-user `AutoConfigURL` is set only while
  modded Discord runs, then restored.
- `config.json` may contain API keys (DeepL, OpenAI-compatible). On Linux and macOS it's
  created with mode 600.

## Terms of Service

Modifying the client or intercepting its traffic is against Discord's ToS. Accounts can be
actioned for it. A throwaway account is safer for experiments.
