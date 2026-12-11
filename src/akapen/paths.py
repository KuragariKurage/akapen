"""Default locations, each overridable by an environment variable."""

import os
import shutil
import tempfile
from pathlib import Path

CONFIG_DIR_ENV = "AKAPEN_CONFIG_DIR"
RULES_ENV = "AKAPEN_RULES"
STATE_DIR_ENV = "AKAPEN_STATE_DIR"
SESSION_DIR_ENV = "AKAPEN_SESSION_DIR"
CLAUDE_PROJECTS_ENV = "AKAPEN_CLAUDE_PROJECTS"
CODEX_SESSIONS_ENV = "AKAPEN_CODEX_SESSIONS"
CLAUDE_BIN_ENV = "AKAPEN_CLAUDE_BIN"
KEYCHAIN_SERVICE_ENV = "AKAPEN_KEYCHAIN_SERVICE"
SECURITY_BIN_ENV = "AKAPEN_SECURITY_BIN"
LAUNCHCTL_BIN_ENV = "AKAPEN_LAUNCHCTL_BIN"
SYSTEMCTL_BIN_ENV = "AKAPEN_SYSTEMCTL_BIN"
DEFAULT_KEYCHAIN_SERVICE = "akapen"
DEFAULT_SECURITY_BIN = "/usr/bin/security"
DEFAULT_LAUNCHCTL_BIN = "/bin/launchctl"


def env_path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name) or default).expanduser().absolute()


def xdg_dir(name: str, fallback: str) -> Path:
    base = os.environ.get(name) or Path.home() / fallback
    return Path(base).expanduser() / "akapen"


def config_dir() -> Path:
    return env_path(CONFIG_DIR_ENV, xdg_dir("XDG_CONFIG_HOME", ".config"))


def rules_path() -> Path:
    return env_path(RULES_ENV, config_dir() / "rules.toml")


def state_dir() -> Path:
    return env_path(STATE_DIR_ENV, xdg_dir("XDG_STATE_HOME", ".local/state"))


def reports_dir() -> Path:
    return state_dir() / "reports"


def evaluations_dir() -> Path:
    return state_dir() / "evaluations"


def session_dir() -> Path:
    return env_path(SESSION_DIR_ENV, Path(tempfile.gettempdir()) / "akapen-sessions")


def claude_projects() -> Path:
    return env_path(CLAUDE_PROJECTS_ENV, Path.home() / ".claude/projects")


def codex_sessions() -> Path:
    return env_path(CODEX_SESSIONS_ENV, Path.home() / ".codex/sessions")


def claude_bin() -> Path:
    found = shutil.which("claude")
    default = Path(found) if found else Path.home() / ".local/bin/claude"
    return env_path(CLAUDE_BIN_ENV, default)


def keychain_service() -> str:
    return os.environ.get(KEYCHAIN_SERVICE_ENV) or DEFAULT_KEYCHAIN_SERVICE


def security_bin() -> str:
    return os.environ.get(SECURITY_BIN_ENV) or DEFAULT_SECURITY_BIN


def launchctl_bin() -> str:
    return os.environ.get(LAUNCHCTL_BIN_ENV) or DEFAULT_LAUNCHCTL_BIN


def systemctl_bin() -> str | None:
    return shutil.which(os.environ.get(SYSTEMCTL_BIN_ENV) or "systemctl")


def launch_agents_dir() -> Path:
    return Path.home() / "Library/LaunchAgents"


def akapen_log_path() -> Path:
    return Path.home() / "Library/Logs/akapen.log"


def systemd_user_dir() -> Path:
    return env_path("XDG_CONFIG_HOME", Path.home() / ".config") / "systemd/user"
