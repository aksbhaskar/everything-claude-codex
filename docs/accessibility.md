# Accessibility

## Read doctor results without symbols

If your terminal or screen reader skips the check marks in ECX doctor, use its structured output.

```bash
~/ecx/bin/ecx doctor --json
```

Find the check by its `name` in the `checks` list. Read the `ok` value for that check.

| Value | Meaning | What to read next |
|---|---|---|
| `true` | Passed | The next check |
| `false` | Failed | The `fix` field and the [troubleshooting guide](troubleshooting.md) |
| `null` | Warning | The `note` field |

A warning can appear even when the overall result is `true`. For example, if doctor cannot check the visibility of a vault, confirm its privacy before sharing notes.

## Checks for ECX contributors

- Keep status and error messages meaningful without colour or icons.
- Add alternative text to architecture diagrams and explain the flow in prose.
- Avoid screenshots as the only source for commands, paths, or configuration values.
- Use logical heading order and descriptive link text in guides.
- Make terminal examples copyable and state the expected result in words.
- Ensure interactive prompts can be completed by keyboard and reviewed before confirmation.

## Reporting a barrier

Include the command, terminal, operating system, and assistive technology used. Redact private memory contents and replace them with a small synthetic example.
