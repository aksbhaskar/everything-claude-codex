# Frequently asked questions

## Which vault is ECX checking?

Run `~/ecx/bin/ecx doctor` and read the vault path on the first line of the report. If it points to a different project, check the intended vault explicitly.

```bash
~/ecx/bin/ecx doctor --vault "$HOME/vault"
```

Replace the example path with yours. This checks that folder without switching the default.

## Should I use a note, chat context or mail?

| What you need | Where it belongs |
|---|---|
| A decision that should survive a new session | The vault’s `.remember/hot.md` |
| A fact you just told the other agent | Recent turns shared through agent-sync |
| A request for the other agent to do something | Agent mail, with a thread for replies |

## How can I test sharing without exposing my notes?

Use the made-up codeword in [Your first handoff](first-handoff.md). If one agent misses it, use [the symptom table](first-handoff.md#if-it-did-not-work) to check the hooks.

## Where should I ask for help?

Ask a question in [Discussions](https://github.com/saksham10arora-dotcom/ecx/discussions) or [report a bug](https://github.com/saksham10arora-dotcom/ecx/issues/new/choose). Keep private notes and credentials out of reports. Follow [SECURITY.md](../SECURITY.md) for security issues.
