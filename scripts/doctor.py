#!/usr/bin/env python3
"""ECX doctor: check every moving part and say exactly how to fix what's broken.

    python3 scripts/doctor.py --vault ~/vault
    python3 scripts/doctor.py --vault ~/vault --hook    (SessionStart: silent when healthy)

Exists because silent failure is the real enemy: a nightly job once failed 120
nights in a row without anyone noticing. Run this any time, or let /boot do it.
Installed as a SessionStart hook for Claude Code and Codex, it runs quietly at the
start of every session and only speaks up when something is broken.
"""
import argparse
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

if __package__:
    from . import ecx_inventory, ecx_advanced, ecx_legacy, ecx_mcp, ecx_packs, ecx_plugin, ecx_qmd
else:
    import ecx_advanced
    import ecx_legacy
    import ecx_inventory
    import ecx_mcp
    import ecx_packs
    import ecx_plugin
    import ecx_qmd

ECX = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser("~")
PYTHON = "python" if os.name == "nt" else "python3"
results = []
failures = []
_checks_log: list = []   # populated when --json is active


def check(ok, name, fix=""):
    results.append(ok)
    if not ok:
        failures.append((name, fix))
    _checks_log.append({"name": name, "ok": ok, "fix": fix if not ok else ""})
    print(f"  {'✓' if ok else '✗'} {name}" + ("" if ok or not fix else f"\n      fix: {fix}"))


def warn(name, note):
    _checks_log.append({"name": name, "ok": None, "note": note})
    print(f"  ! {name}\n      {note}")


def load(path):
    try:
        with open(path, encoding="utf-8") as f:   # settings files are UTF-8, whatever the system's default is
            cfg = json.load(f)
    except Exception:
        return {}
    return cfg if isinstance(cfg, dict) else {}


def commands(cfg):
    hooks = cfg.get("hooks")
    return [h["command"] for groups in (hooks.values() if isinstance(hooks, dict) else ()) if isinstance(groups, list)
            for g in groups if isinstance(g, dict) and isinstance(g.get("hooks"), list)
            for h in g["hooks"] if isinstance(h, dict) and isinstance(h.get("command"), str)]


def hook_runs(cmds, script):
    """Whether this script has a hook, the script is still there, and the Python in front of it can start. Bash reads
    the command, so a Python path it would change (a space or backslashes without quotes) is as good as no hook."""
    for command in cmds:
        if script not in command:
            continue
        try:
            words = [re.sub(r"\\([$`])", r"\1", w) for w in shlex.split(command)]
        except ValueError:   # a quote is never closed
            continue
        if any(os.path.isabs(w) and w.endswith((".py", ".sh")) and not os.path.isfile(w) for w in words):
            continue         # ECX was moved or deleted
        if ".py" not in command:
            return True
        if shutil.which(next((w for w in words if not re.match(r"\w+=", w)), "")):   # NAME=value comes first
            return True
    return False


def session_start(vault):
    """SessionStart hook: say nothing when healthy; otherwise warn the user and tell the agent."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            run(vault, quick=True)
    except Exception:
        return
    if not failures:
        return
    n = len(failures)
    head = f"ECX doctor: {n} thing{'s' if n > 1 else ''} to fix"
    lines = "\n".join(f"- {name}" + (f"\n  fix: {fix}" if fix else "") for name, fix in failures)
    print(json.dumps({
        "systemMessage": f"{head}\n{lines}",
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": f"{head} (checked at session start):\n{lines}\nMention this to the user in one or two "
                                 "lines at the start of your first reply, with the fix, then do what they asked.",
        },
    }))


def main():
    # Print UTF-8 (✓, ·, →). Windows defaults pipes to cp1252, which has none of them.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # None under pythonw
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default=os.environ.get("ECX_VAULT") or ecx_inventory.last_install(HOME)[0]
                    or os.path.join(HOME, "vault"), help="default: the vault you installed ECX for")
    ap.add_argument("--hook", action="store_true", help="SessionStart mode: silent when healthy, a short warning when not")
    ap.add_argument("--json", action="store_true", help="Emit a JSON summary to stdout instead of human-readable text")
    ap.add_argument("--preflight", action="store_true",
                    help="before installing: list the tools ECX uses that are missing, with this system's install command")
    a = ap.parse_args()
    vault = os.path.realpath(os.path.expanduser(a.vault))
    if a.hook:
        session_start(vault)
        return
    if a.json:
        # Suppress human-readable output; collect only structured data
        with contextlib.redirect_stdout(io.StringIO()):
            preflight() if a.preflight else run(vault)
        passed = results.count(True)
        total = len(results)
        print(json.dumps({
            "checks": _checks_log,
            "passed": passed,
            "total": total,
            "ok": passed == total,
        }, indent=2))
        sys.exit(0 if passed == total else 1)
    if a.preflight:
        sys.exit(1 if not preflight() else 0)
    print(f"\nECX doctor · vault: {vault}\n")
    run(vault)
    bad = results.count(False)
    print(f"\n{len(results) - bad}/{len(results)} checks passed" + ("" if not bad else f", {bad} to fix (see above)") + "\n")
    sys.exit(1 if bad else 0)


# --preflight: each tool's package, by package manager. None: it comes with Python there, or isn't a package.
PACKAGES = {
    "git": {"apt": "git", "dnf": "git", "pacman": "git"},
    "bash": {"apt": "bash", "dnf": "bash", "pacman": "bash"},
    "npm": {"apt": "npm", "dnf": "nodejs-npm", "pacman": "npm"},
    "node": {"apt": "nodejs", "dnf": "nodejs", "pacman": "nodejs"},
    "venv": {"apt": "python3-venv", "dnf": None, "pacman": None},
    "gh": {"apt": "gh", "dnf": "gh", "pacman": "github-cli"},
    "notify-send": {"apt": "libnotify-bin", "dnf": "libnotify", "pacman": "libnotify"},
    "crontab": {"apt": "cron", "dnf": "cronie", "pacman": "cronie"},
}
INSTALL = {"apt": "sudo apt install -y", "dnf": "sudo dnf install -y", "pacman": "sudo pacman -S --needed"}


def distro(path="/etc/os-release"):
    """(name, package manager) from os-release: apt, dnf or pacman, or None for anything else."""
    try:
        with open(path, encoding="utf-8") as f:
            info = dict(line.strip().split("=", 1) for line in f if "=" in line)
    except OSError:
        return None, None
    info = {k: v.strip('"\'') for k, v in info.items()}
    ids = {info.get("ID", "")} | set(info.get("ID_LIKE", "").split())
    for manager, family in (("apt", {"debian", "ubuntu"}), ("dnf", {"fedora", "rhel", "centos"}), ("pacman", {"arch"})):
        if ids & family:
            return info.get("PRETTY_NAME") or info.get("ID"), manager
    return info.get("PRETTY_NAME") or info.get("ID"), None


def node_major():
    node = which("node")
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout if node else ""
    except (OSError, subprocess.SubprocessError):
        out = ""
    m = re.match(r"v(\d+)\.", out.strip())
    return int(m.group(1)) if m else None


def systemd_user_session():
    systemctl = which("systemctl")
    try:
        return bool(systemctl) and subprocess.run([systemctl, "--user", "show-environment"], capture_output=True,
                                                  timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def preflight():
    """Before installing: every tool ECX uses, by the part that needs it, and one command for what's missing.
    Changes nothing. False when something the base install needs is missing."""
    linux = sys.platform.startswith("linux")
    name, manager = distro() if linux else (None, None)
    print(f"\nECX preflight · {name or sys.platform}" + (f" ({manager})" if manager else "") + "\n")
    missing = []   # PACKAGES keys

    print("Base install")
    check(sys.version_info >= (3, 9), f"python {sys.version.split()[0]} (3.9 or newer)", "install Python 3.9+")
    for tool in ("git", "bash"):
        found = (ecx_packs.find_git() if sys.platform == "darwin" else which("git")) if tool == "git" else which(tool)
        check(found is not None, tool, f"install {tool}")
        if not found:
            missing.append(tool)

    print("Search (--with-search)")
    node = node_major()
    if not which("npm"):
        warn("npm, to install qmd", "optional: install Node.js 22 or newer with npm, for vault search")
        missing.append("npm")
    elif node is None:   # npm without node, or a node that gives no version: qmd can't run
        warn("Node.js not found or not working: qmd needs 22 or newer", "optional: npm is here, but `node --version` "
             "gave no version. Install Node.js 22 or newer from nodejs.org, with nvm or your package manager")
        if not which("node"):
            missing.append("node")
    elif node < 22:
        warn("Node.js too old: qmd needs 22 or newer", f"optional: this is Node.js {node}. Install 22 or newer from "
             "nodejs.org or with nvm")
    else:
        check(True, "npm and Node.js 22 or newer, for qmd")

    print("Advanced search (--with-search advanced)")
    try:
        import ensurepip   # noqa: F401  Debian and Ubuntu leave it out until python3-venv is installed
        venv = True
    except ImportError:
        venv = False
    if sys.version_info < (3, 10):
        warn("Python 3.10 or newer, for advanced search", "optional: install Python 3.10+ and point ECX_VENV_PYTHON at it")
    elif not venv:
        warn("python venv, for advanced search", "optional: install your distribution's python3-venv package")
        missing.append("venv")
    else:
        check(True, "python venv, for advanced search")

    print("Phone sync (--with-phone)")
    if which("gh"):
        check(True, "gh, the GitHub CLI, for phone sync")
    else:
        warn("gh, the GitHub CLI, for phone sync", "optional: phone sync checks the vault repo is private with it")
        missing.append("gh")

    if linux:
        print("Notifications and the watchdog")
        if which("notify-send"):
            check(True, "notify-send, for notifications")
        else:
            warn("notify-send, for notifications", "optional: without it, ECX doesn't show desktop notifications")
            missing.append("notify-send")
        if systemd_user_session():
            check(True, "systemd user session, for the watchdog")
        elif which("crontab"):
            check(True, "crontab, for the watchdog (no systemd user session)")
        else:
            warn("systemd user session or crontab, for the watchdog", "optional: in WSL, turn on systemd with "
                 "systemd=true in /etc/wsl.conf, or install cron (see docs/linux-wsl.md)")
            missing.append("crontab")

    packages = [PACKAGES[tool][manager] for tool in missing if manager and PACKAGES[tool][manager]]
    if packages:
        print(f"\nInstall what's missing:\n  {INSTALL[manager]} {' '.join(packages)}")
    elif missing:
        print(f"\nMissing: {', '.join(missing)}. Install them with your system's package manager.")
    elif all(c["ok"] for c in _checks_log):
        print("\nEverything ECX uses is here.")
    print("Then: ./install.sh\n")
    return all(results)


def which(name):
    """shutil.which without the current folder, where Windows looks first: a git.exe or gh.cmd there could be anyone's.
    Start programs by the path this returns, because Windows looks up a bare name the same way."""
    if os.name != "nt":
        return shutil.which(name)
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        for ext in os.environ.get("PATHEXT", ".EXE;.CMD;.BAT").split(os.pathsep):
            path = os.path.join(folder.strip('"'), name + ext)
            if ext and os.path.isabs(path) and os.path.isfile(path):
                return path
    return None


def run(vault, quick=False):
    """Every check. quick skips the ones that go over the network (for the session-start hook)."""
    print("Core")
    for path in ecx_mcp.client_paths(HOME):
        try:
            with open(path, encoding="utf-8") as f:
                entry = ecx_mcp.server(json.load(f))
        except (OSError, ValueError):
            continue
        if ecx_mcp.is_ours(entry, ECX, vault):
            script = entry["args"][0]
            check(os.path.isfile(script) and os.path.isfile(entry["command"]),
                  f"ecx-memory registered in {path}", "run scripts/install.py --with-mcp")

    check(sys.version_info >= (3, 9), f"python {sys.version.split()[0]}", "install Python 3.9+")
    git = ecx_packs.find_git() if sys.platform == "darwin" else which("git")
    check(git is not None, "git", "install Apple's command line developer tools (xcode-select --install) or git "
          "from Homebrew" if sys.platform == "darwin" else "install git")
    sync = load(os.path.join(HOME, ".agent-sync", "config.json"))
    installed = isinstance(sync.get("vault"), str) and os.path.realpath(sync["vault"]) == os.path.realpath(vault)
    core = installed and sync.get("core") is True      # what install left out on purpose
    without = sync["without"] if installed and isinstance(sync.get("without"), list) else []
    rerun = "run " + ecx_inventory.pasteable(PYTHON, os.path.join(ECX, "scripts", "install.py"), "--vault", vault,
                                             *["--core"] * core, *[f"--no-{agent}" for agent in without])
    check(os.path.isfile(os.path.join(vault, ".remember", "hot.md")), "hot.md (who you are, right now)", rerun)
    # Check only the agents this vault is set up for (install --no-claude / --no-codex leaves one out).
    # A vault install never touched gets every check, so it is told to run install.
    claude_on = os.path.exists(os.path.join(vault, ".claude", "settings.json"))
    codex_on = os.path.exists(os.path.join(vault, ".codex", "hooks.json"))
    if not (claude_on or codex_on or installed):
        claude_on = codex_on = True
    claude_on, codex_on = claude_on and "claude" not in without, codex_on and "codex" not in without
    skills = ecx_plugin.skills()
    left_out = ()
    if core or (claude_on and not ecx_plugin.enabled(HOME)
                and ecx_inventory.skills_present(HOME, vault, skills) == {"boot"}):   # --core, before it was recorded
        left_out = ("mcp_health.py", "usage_tracker.py", "notify_done.py", "tests_before_done.py")
        warn("small install (--core), without the other skills and hooks", "optional: run ./install.sh to add them")
    if claude_on:
        if ecx_plugin.enabled(HOME):
            check(True, "skills: ECX plugin on in Claude Code (/ecx:boot, ...)", "")
        else:
            available = ecx_inventory.skills_present(HOME, vault, skills)
            label = f"Claude skills available ({len(available)}/{len(skills)})"
            if available and len(available) < len(skills) and not left_out:
                warn(label, "Optional skills missing: " + ", ".join(sorted(set(skills) - available)))
            elif not left_out or not available:
                check(bool(available), label, fix=rerun)

    print("Hooks")
    v, c = [], ""   # the left-out agent's hooks read as empty (phone sync below looks at both)
    if not (claude_on or codex_on):
        warn("no Claude Code or Codex hooks: this vault is set up for other agents only", "")
    if claude_on:
        global_cfg = load(os.path.join(HOME, ".claude", "settings.json"))
        vault_cfg = load(os.path.join(vault, ".claude", "settings.json"))
        if global_cfg.get("disableAllHooks") or vault_cfg.get("disableAllHooks"):
            check(False, "Claude Code hooks are on (disableAllHooks)", "take disableAllHooks out of ~/.claude/settings.json "
                  "and the vault's .claude/settings.json: with it, no hook runs, the danger guard included")
        g = commands(global_cfg)
        global_guard = hook_runs(g, "guard_dangerous.py") or ecx_inventory.guard(global_cfg)
        vault_guard = not global_guard and ecx_inventory.guard(vault_cfg)
        where = "vault" if vault_guard else "global"
        check(global_guard or vault_guard, f"{where}: guard_dangerous.py", rerun)
        for script in ("mcp_health.py", "usage_tracker.py", "notify_done.py", "tests_before_done.py"):
            if script not in left_out:
                check(hook_runs(g, script), f"global: {script}", rerun)
        v = commands(vault_cfg)
        for script, label in (("session_context.sh", "session context"), ("inject --me claude", "agent-sync"),
                              ("update_hot.py", "hot.md refresh after /compact"), ("doctor.py", "session-start doctor")):
            check(hook_runs(v, script), f"vault: {label}", rerun)
    if codex_on:
        # Codex runs hooks in PowerShell on Windows, which hook_runs doesn't read
        runs = hook_runs if os.name != "nt" else lambda cmds, script: script in " ".join(cmds)
        codex = commands(load(os.path.join(vault, ".codex", "hooks.json")))
        c = " ".join(codex)
        found = runs(codex, "--me codex")
        check(found, "Codex: agent-sync", rerun + ", then in Codex: /hooks, press t")
        if "tests_before_done.py" not in left_out:
            found = runs(commands(load(os.path.join(HOME, ".codex", "hooks.json"))), "tests_before_done.py")
            check(found, "Codex: tests before done", rerun + ", then in Codex: /hooks, press t")

    search = ecx_qmd.vault_state(HOME, vault)
    external = ecx_inventory.existing_search(load(os.path.join(vault, ".mcp.json")))
    if external and not search:
        print("Search")
        check(True, "Vault search configured: " + ", ".join(external))
    if search and search.get("qmd") is False:
        print("Search")
        warn("qmd keyword search is not set up", "install Node.js (npm) or Bun, then re-run "
             f"./install.sh --vault {json.dumps(vault)} --with-search advanced")
    elif search:
        print("Search")
        qmd = which("qmd")
        check(qmd is not None, "qmd on PATH (vault search)",
              f"install it with: npm install -g {ecx_qmd.PACKAGE}, then re-run ./install.sh --with-search")
        if qmd:
            present = ecx_qmd.has_collection(qmd, timeout=8)
            if present is None:
                warn("qmd did not list its collections", "run: qmd collection list")
            else:
                check(present, f"qmd collection {ecx_qmd.COLLECTION}",
                      f"re-run ./install.sh --vault {json.dumps(vault)} --with-search {search.get('level', 'keyword')}")

    if search and "advanced" in search:
        advanced_checks(vault, search, quick)

    if ecx_packs.load_state(HOME):
        print("Skill packs")
        ecx_packs.doctor(HOME, check, warn)

    print("Retired parts")
    settings = [os.path.join(HOME, ".claude", "settings.json"), os.path.join(vault, ".claude", "settings.json"),
                os.path.join(vault, ".codex", "hooks.json"), os.path.join(HOME, ".codex", "hooks.json")]
    left = [p for p in settings if ecx_legacy.retired_hooks(load(p))]
    mcp = load(os.path.join(vault, ".mcp.json"))
    if ecx_legacy.strip_search(mcp if isinstance(mcp, dict) else {}, HOME, vault):
        left.append(os.path.join(vault, ".mcp.json"))
    links = ecx_legacy.dangling_links([os.path.join(HOME, ".claude", "skills"), os.path.join(HOME, ".agents", "skills")], ECX)
    if left or links:
        where = ", ".join(p.replace(HOME, "~") for p in left)
        warn("retired hooks or links from an older ECX remain" + (f" in {where}" if where else "")
             + (f" ({len(links)} broken skill link{'s' if len(links) != 1 else ''})" if links else ""),
             "re-run install to clean up: ./install.sh --vault " + json.dumps(vault))
    else:
        check(True, "no retired hooks or links left from older versions")

    if sys.platform.startswith("linux") and os.path.exists(os.path.join(HOME, ".config", "systemd", "user", "ecx-wake.service")):
        watchdog_checks()

    print("Phone vault")
    remote = subprocess.run([git, "-C", vault, "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip() if git else ""
    if not remote:
        warn("no GitHub remote", "optional: push the vault to a PRIVATE repo, then install with --with-phone")
    else:
        check(True, f"remote: {remote}")
        gh = which("gh")
        if gh and not quick:
            out = subprocess.run([gh, "repo", "view", remote, "--json", "isPrivate", "-q", ".isPrivate"], capture_output=True, text=True).stdout.strip()
            if out in ("true", "false"):
                check(out == "true", "vault repo is private", "make the vault repo private: it holds your notes")
            else:   # signed out, offline, or not on GitHub
                warn("could not check that the vault repo is private", "run: gh auth status. If the repo isn't on GitHub, "
                     "make sure yourself that nobody else can read it: it holds your notes")
        phone_sync = "phone-vault/sync.sh" in " ".join(v + [c])
        if phone_sync and os.environ.get("ECX_ALLOW_PUBLIC_VAULT") != "1":
            # sync.sh confirms the repo is private through gh before every push, and skips the push if it can't
            signed_in = bool(gh) and subprocess.run([gh, "auth", "token"], capture_output=True).returncode == 0
            check(signed_in, "GitHub CLI signed in (sync checks the repo is private before each push)",
                  "install the GitHub CLI and run: gh auth login")
        log = os.path.join(HOME, ".vault-sync", "sync.log")
        if os.path.exists(log):
            with open(log, encoding="utf-8", errors="replace") as f:
                last = f.read().strip().splitlines()[-1:] or [""]
            bad = ("CONFLICT", "failed", "skipped", "REFUSED", "git busy", "vault missing")
            name = f"last sync: {last[0][:60]}"
            if "(offline?)" in last[0]:
                warn(name, f"the next reply tries again; if you are online, read {log} for more details")
            else:
                check(not any(w in last[0] for w in bad), name, f"read {log}")
        if phone_sync:
            # sync.sh only runs on master. On any other branch it logs "skip: not on master" and never syncs.
            branch = subprocess.run([git, "-C", vault, "symbolic-ref", "--short", "HEAD"],
                                    capture_output=True, text=True).stdout.strip()
            check(branch == "master", "vault is on master (phone sync only runs there)",
                  f"the vault is on {branch or 'no branch'}: rename it with `git branch -m master` in the vault, push "
                  "master, and make it the default branch on GitHub")


def watchdog_checks():
    """Linux, once `watchdog on` wrote its unit: is the systemd user service running, and does it outlive a logout?"""
    print("Agent mail watchdog")
    systemctl, loginctl = which("systemctl"), which("loginctl")
    state = subprocess.run([systemctl, "--user", "is-active", "ecx-wake"], capture_output=True,
                           text=True).stdout.strip() if systemctl else ""
    if not state:   # no systemd user session: the unit is written, but nothing runs it
        try:
            cron = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
        except OSError:
            cron = ""
        jobs = [line for line in cron.splitlines() if not line.lstrip().startswith("#")]   # a commented job doesn't run
        check(any("watchdog check" in line for line in jobs), "watchdog runs from cron (no systemd user session)",
              "add the cron line from docs/linux-wsl.md, or turn on systemd (WSL: systemd=true in /etc/wsl.conf)")
        return
    on = ecx_inventory.pasteable(PYTHON, os.path.join(ECX, "agent-sync", "sync.py"), "watchdog", "on")
    check(state == "active", "watchdog running (systemd: ecx-wake)",
          f"run {on}. If it stops again, read: journalctl --user -u ecx-wake")
    linger = subprocess.run([loginctl, "show-user", str(os.getuid()), "--property=Linger", "--value"],
                            capture_output=True, text=True).stdout.strip() if loginctl else ""
    if linger == "no":
        warn("watchdog stops when you log out (lingering is off)", "optional: run loginctl enable-linger, "
             "so it keeps running after you log out or close SSH, and starts at boot")


def advanced_checks(vault, search, quick):
    """--with-search advanced: the venv, its packages, the index, the MCP entry and Ollama (warn only)."""
    print("Advanced search")
    ecx_advanced.shared.load_settings(vault)
    rerun = f"re-run ./install.sh --vault {json.dumps(vault)} --with-search advanced"
    py = ecx_advanced.venv_python(HOME)
    venv_ok = os.path.isfile(py)
    check(venv_ok, "advanced search venv (~/.ecx/venv)", rerun)
    if venv_ok:
        mods = ["chromadb", "lightrag"] + (["torch", "open_clip"] if search.get("images") else [])
        # quick (session start): is each package installed; full: does it import
        code = ("import importlib.util, sys; sys.exit(0 if all(importlib.util.find_spec(m) for m in %r) else 1)" % mods
                if quick else "import " + ", ".join(mods))
        try:
            ok = subprocess.run([py, "-c", code], capture_output=True, timeout=120).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        check(ok, f"advanced search packages import in the venv ({', '.join(mods)})",
              f"{rerun} (pip's output is in ~/.ecx/advanced-install.log)")
    if ecx_advanced.running(HOME, vault):
        warn("advanced search index is still being built", "search works once it finishes; progress is in ~/.ecx/advanced-index.log")
    else:
        chroma = os.path.join(ecx_advanced.index_dir(HOME, vault), "chroma_db")
        check(os.path.isdir(chroma), "advanced search index",
              f"{PYTHON} {ECX}/scripts/ecx_advanced.py reindex --vault {json.dumps(vault)} --force, then read ~/.ecx/advanced-index.log")
    if (search.get("advanced") or {}).get("mcp_json"):
        cfg = load(os.path.join(vault, ".mcp.json"))
        servers = cfg.get("mcpServers") if isinstance(cfg, dict) else None
        check(isinstance(servers, dict) and ecx_advanced.SERVER in servers,
              f"advanced search server registered for Claude Code ({ecx_advanced.SERVER})", rerun)
    if not shutil.which("ollama"):
        warn("Ollama not installed (knowledge graph off)", "semantic search works without it; for the graph get Ollama at "
             f"https://ollama.com/download, then {rerun}")
    elif not quick:
        models = ecx_advanced.shared.ollama_models()
        if models is None:
            warn("Ollama not reachable (knowledge graph off)", "open the Ollama app or run: ollama serve")
        elif not ecx_advanced.shared.has_model(models, ecx_advanced.shared.EMBED_MODEL):
            warn("Ollama has no embedding model (nomic-embed-text, or ECX_EMBED_MODEL)",
                 f"run: ollama pull {ecx_advanced.shared.EMBED_MODEL}")


if __name__ == "__main__":
    main()
