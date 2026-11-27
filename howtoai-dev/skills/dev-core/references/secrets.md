# Secrets for local tools

How a user hands a secret (an API token, key, or password) to a tool that runs on their own computer, such as a script a dev change adds or a CLI the user runs locally. Every dev skill follows it when a plan, a build, a test, or a deploy needs such a secret. Signing in to a CLI that has its own login (`gh auth login`, `az login`) stays with that CLI, and a project's own secret store (for example .NET user secrets, `.env.test`, or the CI secret store) stays where the project's workbook puts it. The user chose this pattern on 2026-11-27, after a token was pasted into chat.

## Never in chat

- Never ask the user to paste, type, or send a secret in chat, and never put one in a file, a commit, a command line, a log, or a message, because chat transcripts and logs are kept and can be read later.
- If a secret is pasted into chat anyway, do not use, repeat, or store it. Tell the user it must be treated as exposed and regenerated at its service, and log it without the value in the workspace's security findings log (for example `FINDINGS.md`) when the workspace has one. That one entry is allowed in every dev skill, also where its rules limit writes to the change folder or the working tree, because an exposed secret must be recorded where the team triages security findings.

## The user sets it

The recommended option: the user runs one command in their own PowerShell terminal, never through an agent's shell or a terminal tab the agent types into. It prompts without echoing, so the value never enters the chat, a file, a command line, or the shell history; the history holds only the command. The variable name and prompt below are examples; use the tool's own.

```powershell
$t = Read-Host 'ClickUp API token' -AsSecureString; [Environment]::SetEnvironmentVariable('CLICKUP_API_TOKEN', [Net.NetworkCredential]::new('', $t).Password, 'User')
```

Give the user this command with the tool's variable name and a prompt naming the service, and ask them to say when it is done. Tell them that terminals opened before it see the variable only after they are reopened, and that a token copied through the clipboard can stay in Windows clipboard history (Win+V), which they can clear. To remove the value later, the user runs:

```powershell
[Environment]::SetEnvironmentVariable('CLICKUP_API_TOKEN', $null, 'User')
```

## The tool reads it

- Read the variable at run time: first the process environment, then, on Windows, the user's `HKCU\Environment` registry value, because a process that was already running (an agent session, an open terminal) does not see a user variable set after it started.
- Never print, log, or write the value, also not in errors or debug output; a check prints only whether the variable is set.
- When it is missing, stop with a clear message that names the variable and how to set it, never with a traceback or a silent fallback.
- Tests never use a real secret: they set a placeholder variable, or check the missing-variable message with the registry lookup stubbed (for example by patching `winreg` or `sys.platform`), because on a computer where the user has set the variable the reader would otherwise find the real value.

In Python:

```python
import os
import sys


def read_secret(name: str) -> str:
    """Return the secret in the user environment variable `name`, or exit."""
    value = os.environ.get(name)
    if not value and sys.platform == "win32":
        # A user variable set after this process started is only in the registry.
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _ = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            value = None
    if not value:
        sys.exit(f"{name} is not set. Set it in your own PowerShell terminal "
                 "with the hidden-prompt command in this tool's instructions, then run again.")
    return value
```

## Its limits

State these to the user when proposing the option:

- The value is stored unencrypted in the user's registry hive and can be read by every process that runs as that user.
- When that is not enough (a shared computer, a production or high-privilege secret), use a stronger store instead: Windows Credential Manager (for example through the Python `keyring` package) or a vault such as Azure Key Vault.
