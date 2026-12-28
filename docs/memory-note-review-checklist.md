# Memory note review checklist

Use this when a new Claude Code or Codex session repeats an old decision. ECX loads `.remember/hot.md` at session start, so an outdated line there can affect both agents.

## Trace a stale decision

Suppose a project moved from port 3000 to 4000 and the next session still suggests 3000. Run this from the vault root.

```bash
grep -n '3000' .remember/hot.md
```

Compare the matching lines with the current project config. If the old port only appears in a historical note, keep the history. If it is listed as current, update that entry with the new value, date and a link to the config. Avoid replacing every occurrence across the vault.

## Content

- Give the note a title that names the project, feature, or decision.
- State the fact or preference in the first few lines.
- Separate confirmed facts from assumptions and open questions.
- Link to the relevant file, issue, or command where possible.

## Safety

- Remove passwords, tokens, private keys, and personal data.
- Avoid copying terminal output that contains local paths or secrets.
- Mark instructions that could delete, overwrite, or publish data.
- Check that quoted commands are safe to run in the stated context.

## Freshness

- Add a date when the note depends on a version or temporary workaround.
- Replace notes that describe behaviour which has since changed.
- Remove duplicate notes or point them to one current source.
- Confirm that file names and commands still exist in the repository.

## Review

- Search for the note using the words another agent is likely to use.
- Read it without the original conversation and check that it still makes sense.
- Keep the note short enough to scan before starting work.

Start a fresh session in that vault and ask which port to use and where it found the answer. If one agent still misses the change, check [the handoff troubleshooting table](first-handoff.md#if-it-did-not-work).
