# Privacy Policy · 肯度助手 (Kendu Assistant)

Effective: 2026-12-26

## Data collection

This application does **not** collect, store, or transmit personal data to any service operated by the maintainer.

- Institution names, addresses, contacts, phone numbers, certificate numbers, call scripts, password vault entries, task history, and diagnostics are stored **only on the local machine** (under the user-selected data folder, default on a non-system drive).
- No telemetry, analytics, account login, or cloud sync is implemented.

## Outbound network requests

1. **Public website access** when the user explicitly starts a collection task (the target public institution directory).
2. **Update check**: reads a public `version.json` manifest from Gitee or GitHub (with automatic fallback to jsDelivr / GitHub API), and downloads the public exe/chunks only after the user confirms an update. No user data is included in these requests.
3. **Optional LAN update source**: only if the user explicitly configures a company shared folder.

## Code signing policy

Free code signing is provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org). See [README.md](README.md#code-signing-policy).

## Contact

Maintainer: `77EvenChan` via GitHub issues at https://github.com/77EvenChan/kdzs/issues
