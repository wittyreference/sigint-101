# ABOUTME: Exact open-pair attestation, course/saved-state validation, and systemd unit settings
# ABOUTME: loading/parsing + R2-1 parity fingerprint checks for private read-only updater trials.

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, TemplateSyntaxError

import sigint101

from .exam import LEITNER_BOXES, ExamStore, Pool
from .lessons import CHECK_STAGE, SORT_ANSWERS, Lesson
from .migrations import EXAM_SCHEMA_VERSION, PROGRESS_SCHEMA_VERSION
from .operate import INSTRUMENTS
from .progress import (
    CHECK,
    CHECK_RETRY,
    PREDICTION,
    PREDICTION_AFTER_REVEAL,
    STAGE_LAYOUT_PLACE_PREFIX,
    Progress,
    is_retired_answer,
    is_retired_lesson,
    is_retired_stage,
    stage_layout_migration,
    stage_layout_place_key,
)
from .snapshot import GENERATION_MARKER_FILENAME
from .units import unit_for_lesson

RELEASE_MANIFEST_FILENAME = "release.json"

# Shipped lesson IDs required by default when validating a full course pack directory.
SHIPPED_REQUIRED_LESSONS: frozenset[int] = (frozenset(range(1, 30)) - {5}) | {39}

REQUIRED_TEMPLATES: tuple[str, ...] = (
    "base.html",
    "home.html",
    "unit.html",
    "console.html",
    "operate.html",
    "logbook.html",
    "exam.html",
    "exam_sim.html",
    "exam_results.html",
    "error.html",
    "_panels.html",
    "_tilegrid.html",
    "_exam_figure.html",
)

SUPPORTED_UNIT_DIRECTIVES: frozenset[str] = frozenset(
    {
        "Environment",
        "ExecStart",
        "WorkingDirectory",
        "Restart",
        "RestartSec",
        "TimeoutStartSec",
        "TimeoutStopSec",
        "KillMode",
        "KillSignal",
        "SyslogIdentifier",
        "StandardOutput",
        "StandardError",
    }
)

# F1/F5/F10: unit or drop-in settings must never redirect release paths or inject linker hooks.
FORBIDDEN_UNIT_ENV_VARS: frozenset[str] = frozenset(
    {
        "SIGINT101_PACK_DIR",
        "SIGINT101_DATA_DIR",
        "SIGINT101_POOL_PATH",
    }
)
FORBIDDEN_UNIT_ENV_PREFIXES: tuple[str, ...] = ("PYTHON", "LD_")

# Drop-ins may only set Environment= under [Service]; replacing ExecStart, WorkingDirectory, etc.
# changes execution semantics outside what the trial models (F5).
ALLOWED_DROPIN_DIRECTIVES: frozenset[str] = frozenset({"Environment"})


class ValidationError(RuntimeError):
    """Raised when an open release/data pair, course asset, or saved-state row fails validation."""


class UnitSettingsError(ValueError):
    """Raised when systemd unit/drop-in settings are malformed, unsupported, or drifted."""


def _validate_unit_env_name(name: str) -> None:
    if not name:
        raise UnitSettingsError("empty environment variable name in Environment=")
    if name in FORBIDDEN_UNIT_ENV_VARS or name.startswith(FORBIDDEN_UNIT_ENV_PREFIXES):
        raise UnitSettingsError(
            f"forbidden environment variable in unit/drop-in settings: {name}"
        )


def is_forbidden_trial_env_var(name: str) -> bool:
    """True for env vars that must never enter a trial child from unit/manager environment."""
    return name in FORBIDDEN_UNIT_ENV_VARS or name.startswith(FORBIDDEN_UNIT_ENV_PREFIXES)


@dataclass(frozen=True)
class UnitSettings:
    """Structured effective systemd [Service] settings without shell evaluation or secret logs."""

    exec_start: str | None = None
    working_directory: str | None = None
    manager_env: dict[str, str] = field(default_factory=dict)
    unit_env: dict[str, str] = field(default_factory=dict)
    dropin_env: dict[str, str] = field(default_factory=dict)
    other_directives: dict[str, str] = field(default_factory=dict)

    @property
    def env(self) -> dict[str, str]:
        merged = dict(self.manager_env)
        merged.update(self.unit_env)
        merged.update(self.dropin_env)
        return merged

    def unit_only(self) -> UnitSettings:
        """Return only the unit file's own Environment= values for R2-1 parity (F8)."""
        return UnitSettings(unit_env=dict(self.unit_env))

    def __repr__(self) -> str:
        fp = compute_settings_fingerprint(self)[:12]
        return (
            f"UnitSettings(manager_env_keys={sorted(self.manager_env)!r}, "
            f"unit_env_keys={sorted(self.unit_env)!r}, "
            f"dropin_env_keys={sorted(self.dropin_env)!r}, "
            f"directives={sorted(self.other_directives)!r}, fingerprint={fp!r})"
        )


def _tokenize_systemd_env_value(raw: str, *, allow_escapes: bool = False) -> list[str]:
    """Split a systemd Environment= RHS into assignments without any shell evaluation."""
    tokens: list[str] = []
    buf: list[str] = []
    in_quote: str | None = None
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if in_quote is not None:
            if ch == "\\" and in_quote == '"' and i + 1 < n:
                if not allow_escapes:
                    raise UnitSettingsError(
                        "unescaped backslash escape in Environment=; read effective settings "
                        "from systemd rather than guessing"
                    )
                buf.append(raw[i + 1])
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
                i += 1
                continue
            buf.append(ch)
            i += 1
            continue
        if ch in ('"', "'"):
            in_quote = ch
            i += 1
            continue
        if ch.isspace():
            if buf:
                tokens.append("".join(buf))
                buf = []
            i += 1
            continue
        if ch == "\\" and not allow_escapes:
            raise UnitSettingsError(
                "backslash escape in Environment=; read effective settings from systemd"
            )
        buf.append(ch)
        i += 1
    if in_quote is not None:
        raise UnitSettingsError("unterminated quote in systemd Environment= directive")
    if buf:
        tokens.append("".join(buf))
    return tokens


def _apply_unit_text(
    text: str,
    *,
    is_dropin: bool,
    unit_env: dict[str, str],
    dropin_env: dict[str, str],
    state: dict[str, object],
    allow_unexpanded: bool = False,
) -> None:
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if section != "Service":
            continue
        if "=" not in line:
            raise UnitSettingsError(f"malformed [Service] line: {line!r}")
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if is_dropin:
            if key not in ALLOWED_DROPIN_DIRECTIVES:
                raise UnitSettingsError(f"unsupported drop-in directive: {key}")
        elif key not in SUPPORTED_UNIT_DIRECTIVES:
            raise UnitSettingsError(f"unsupported systemd execution setting: {key}")
        if key == "Environment":
            target = dropin_env if is_dropin else unit_env
            if not value:
                target.clear()
                if is_dropin:
                    unit_env.clear()
                continue
            for item in _tokenize_systemd_env_value(value, allow_escapes=allow_unexpanded):
                if "=" not in item:
                    raise UnitSettingsError("malformed Environment= assignment without '='")
                env_k, env_v = item.split("=", 1)
                _validate_unit_env_name(env_k)
                if not allow_unexpanded and ("%" in env_v or "\\" in env_v):
                    raise UnitSettingsError(
                        f"unexpanded systemd specifier or escape in {env_k}; "
                        "obtain effective settings via systemctl --user show"
                    )
                target[env_k] = env_v
        elif key == "ExecStart":
            state["exec_start"] = value or None
        elif key == "WorkingDirectory":
            state["working_directory"] = value or None
        else:
            other = state["other_directives"]
            assert isinstance(other, dict)
            other[key] = value


def parse_systemd_unit_config(
    unit_text: str,
    dropin_texts: Sequence[str] = (),
) -> UnitSettings:
    """Parse structured [Service] unit/drop-in text, refusing drop-in overrides and guesses."""
    unit_env: dict[str, str] = {}
    dropin_env: dict[str, str] = {}
    state: dict[str, object] = {
        "exec_start": None,
        "working_directory": None,
        "other_directives": {},
    }
    _apply_unit_text(
        unit_text, is_dropin=False, unit_env=unit_env, dropin_env=dropin_env, state=state
    )
    for dropin in dropin_texts:
        _apply_unit_text(
            dropin, is_dropin=True, unit_env=unit_env, dropin_env=dropin_env, state=state
        )
    return UnitSettings(
        exec_start=state["exec_start"],  # type: ignore[arg-type]
        working_directory=state["working_directory"],  # type: ignore[arg-type]
        unit_env=unit_env,
        dropin_env=dropin_env,
        other_directives=dict(state["other_directives"]),  # type: ignore[arg-type]
    )


def _default_systemctl_runner(args: list[str]) -> str:
    proc = subprocess.run(
        args,
        capture_output=True,
        text=True,
        close_fds=True,
        timeout=10,
    )
    if proc.returncode != 0:
        raise UnitSettingsError(f"{' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def _inspect_dropin_directives(dropin_path: Path) -> set[str]:
    """Validate a drop-in sets ONLY Environment= under [Service] and return its env keys."""
    try:
        text = dropin_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UnitSettingsError(f"cannot read drop-in {dropin_path.name}: {exc}") from exc
    section = ""
    keys: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if section != "Service":
            continue
        if "=" not in line:
            raise UnitSettingsError(f"malformed [Service] line in drop-in {dropin_path.name}")
        key, value = line.split("=", 1)
        key = key.strip()
        if key not in ALLOWED_DROPIN_DIRECTIVES:
            raise UnitSettingsError(
                f"unsupported drop-in directive {key!r} in {dropin_path.name}"
            )
        val = value.strip()
        if val:
            for item in _tokenize_systemd_env_value(val, allow_escapes=True):
                if "=" in item:
                    env_k = item.split("=", 1)[0]
                    _validate_unit_env_name(env_k)
                    keys.add(env_k)
    return keys


def _inspect_unit_env_keys(unit_path: Path) -> set[str]:
    """Extract the Environment= variable names declared in the base unit file."""
    try:
        text = unit_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UnitSettingsError(f"cannot read unit file {unit_path.name}: {exc}") from exc
    section = ""
    keys: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if section != "Service" or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() != "Environment":
            continue
        val = value.strip()
        if not val:
            keys.clear()
            continue
        for item in _tokenize_systemd_env_value(val, allow_escapes=True):
            if "=" in item:
                env_k = item.split("=", 1)[0]
                _validate_unit_env_name(env_k)
                keys.add(env_k)
    return keys


def load_systemd_unit_settings(
    unit: str = "sigint101.service",
    *,
    runner: Callable[[list[str]], str] | None = None,
) -> UnitSettings:
    """Obtain effective unit + manager settings directly from systemd (F5).

    Reads `systemctl --user show-environment` and `systemctl --user show <unit>` so systemd's
    own specifier expansion (%h), C-escape handling, and line continuations are authoritative.
    Refuses drop-ins that set directives other than Environment=, unsupported execution settings,
    and PYTHON*/LD_*/release-path env overrides.
    """
    run = runner or _default_systemctl_runner

    # 1) Inherited user-manager session environment (excluding forbidden trial variables).
    mgr_out = run(["systemctl", "--user", "show-environment"])
    manager_env: dict[str, str] = {}
    for line in mgr_out.splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k and not is_forbidden_trial_env_var(k):
            manager_env[k] = v

    # 2) Effective unit properties from systemd.
    show_args = [
        "systemctl",
        "--user",
        "show",
        unit,
        "-p",
        "FragmentPath",
        "-p",
        "DropInPaths",
        "-p",
        "Environment",
        "-p",
        "EnvironmentFiles",
        "-p",
        "UnsetEnvironment",
        "-p",
        "ExecStart",
        "-p",
        "WorkingDirectory",
        "-p",
        "DynamicUser",
        "-p",
        "PrivateTmp",
        "-p",
        "RootDirectory",
        "-p",
        "ProtectSystem",
        "-p",
        "User",
        "-p",
        "Group",
    ]
    show_out = run(show_args)
    props: dict[str, str] = {}
    for line in show_out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()

    # Refuse unsupported effective execution settings.
    if props.get("EnvironmentFiles"):
        raise UnitSettingsError("unsupported systemd execution setting: EnvironmentFiles")
    if props.get("UnsetEnvironment"):
        raise UnitSettingsError("unsupported systemd execution setting: UnsetEnvironment")
    for bool_prop in ("DynamicUser", "PrivateTmp"):
        if props.get(bool_prop, "").lower() == "yes":
            raise UnitSettingsError(f"unsupported systemd execution setting: {bool_prop}=yes")
    for str_prop in ("RootDirectory", "User", "Group"):
        if props.get(str_prop):
            raise UnitSettingsError(f"unsupported systemd execution setting: {str_prop}")
    protect_sys = props.get("ProtectSystem", "").lower()
    if protect_sys not in ("", "no"):
        raise UnitSettingsError(
            f"unsupported systemd execution setting: ProtectSystem={protect_sys}"
        )

    # Inspect every drop-in file to ensure drop-ins only set Environment=.
    dropin_keys: set[str] = set()
    raw_dropins = props.get("DropInPaths", "").strip()
    if raw_dropins:
        for dp in raw_dropins.split():
            dropin_keys.update(_inspect_dropin_directives(Path(dp)))

    unit_keys: set[str] = set()
    frag = props.get("FragmentPath", "").strip()
    if frag and Path(frag).is_file():
        unit_keys = _inspect_unit_env_keys(Path(frag))

    # Parse systemd's already-expanded effective Environment= property.
    unit_env: dict[str, str] = {}
    dropin_env: dict[str, str] = {}
    raw_env = props.get("Environment", "")
    if raw_env:
        for item in _tokenize_systemd_env_value(raw_env, allow_escapes=True):
            if "=" not in item:
                raise UnitSettingsError("malformed systemd Environment property entry")
            env_k, env_v = item.split("=", 1)
            _validate_unit_env_name(env_k)
            if env_k in dropin_keys:
                dropin_env[env_k] = env_v
            elif env_k in unit_keys or not unit_keys:
                unit_env[env_k] = env_v
            else:
                dropin_env[env_k] = env_v

    return UnitSettings(
        exec_start=props.get("ExecStart") or None,
        working_directory=props.get("WorkingDirectory") or None,
        manager_env=manager_env,
        unit_env=unit_env,
        dropin_env=dropin_env,
    )


def compute_settings_fingerprint(settings: UnitSettings) -> str:
    """Return a SHA-256 fingerprint of structured environment settings without exposing values."""
    payload = {
        "manager_env": sorted(settings.manager_env.items()),
        "unit_env": sorted(settings.unit_env.items()),
        "dropin_env": sorted(settings.dropin_env.items()),
    }
    canonical = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def check_unit_settings_parity(
    *,
    recorded_fingerprint: str,
    current_settings: UnitSettings,
    serving_marker_exists: bool,
) -> bool:
    """Enforce R2-1 parity: unit-only env before serving marker; never refuse served boots."""
    if serving_marker_exists:
        return True
    actual = compute_settings_fingerprint(current_settings.unit_only())
    if not hmac.compare_digest(actual, recorded_fingerprint):
        raise UnitSettingsError(
            "unit settings parity drift detected before serving marker was written"
        )
    return True


def write_release_manifest(
    release_root: str | Path,
    *,
    release_id: str,
    commit: str,
) -> Path:
    """Write a canonical release.json manifest at the root of a candidate release tree."""
    root = Path(release_root)
    payload = {"release_id": release_id, "commit": commit}
    manifest_path = root / RELEASE_MANIFEST_FILENAME
    manifest_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest_path


def read_release_manifest(package_root: str | Path) -> dict:
    """Read and validate release.json from an imported package's actual root directory."""
    root = Path(package_root).resolve()
    manifest_path = root / RELEASE_MANIFEST_FILENAME
    if not manifest_path.is_file():
        raise ValidationError(
            f"release manifest is missing at {root.name}/{RELEASE_MANIFEST_FILENAME}"
        )
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValidationError(f"release manifest cannot be parsed: {exc}") from exc
    if not isinstance(data, dict):
        raise ValidationError("release manifest must be a JSON object")
    release_id = data.get("release_id")
    commit = data.get("commit")
    if not isinstance(release_id, str) or not release_id.strip():
        raise ValidationError("release manifest is missing a valid release_id")
    if not isinstance(commit, str) or not commit.strip():
        raise ValidationError("release manifest is missing a valid commit")
    st = os.stat(root)
    return {
        "release_id": release_id,
        "commit": commit,
        "package_root": str(root),
        "st_dev": st.st_dev,
        "st_ino": st.st_ino,
    }


def read_generation_marker(data_dir: str | Path) -> dict:
    """Read and validate generation.json from the open data generation directory."""
    root = Path(data_dir).resolve()
    marker_path = root / GENERATION_MARKER_FILENAME
    if not marker_path.is_file():
        raise ValidationError(
            f"data generation marker is missing: {GENERATION_MARKER_FILENAME}"
        )
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValidationError(f"data generation marker cannot be parsed: {exc}") from exc
    if not isinstance(data, dict):
        raise ValidationError("data generation marker must be a JSON object")
    gen_id = data.get("generation_id")
    if not isinstance(gen_id, str) or not gen_id.strip():
        raise ValidationError("data generation marker is missing a valid generation_id")
    st = os.stat(root)
    return {
        "generation_id": gen_id,
        "data_dir": str(root),
        "st_dev": st.st_dev,
        "st_ino": st.st_ino,
    }


def open_sqlite_identity(conn: sqlite3.Connection) -> dict:
    """Inspect an actually open SQLite connection's file path, device/inode, head, and mode."""
    db_rows = conn.execute("PRAGMA database_list").fetchall()
    main_file = next((row[2] for row in db_rows if row[1] == "main"), "")
    if not main_file:
        raise ValidationError("open SQLite connection has no backing file")
    resolved = Path(main_file).resolve()
    st = os.stat(resolved)
    user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    return {
        "path": str(resolved),
        "st_dev": st.st_dev,
        "st_ino": st.st_ino,
        "user_version": user_version,
        "journal_mode": journal_mode,
    }


def _path_identity(path: Path) -> dict:
    resolved = path.resolve()
    st = os.stat(resolved)
    return {"path": str(resolved), "st_dev": st.st_dev, "st_ino": st.st_ino}


def attest_open_pair(
    *,
    progress: Progress,
    exam_store: ExamStore,
    data_dir: str | Path,
    pack_dir: str | Path | None = None,
    pool_path: str | Path | None = None,
    package_root: str | Path | None = None,
    require_release_manifest: bool = True,
    settings_fingerprint: str | None = None,
) -> dict:
    """Build a live attestation from actual imported package, pack, pool, and open DB handles."""
    actual_pkg_root = (
        Path(package_root).resolve()
        if package_root is not None
        else Path(sigint101.__file__).resolve().parent.parent
    )
    if require_release_manifest:
        release_info = read_release_manifest(actual_pkg_root)
    else:
        st = os.stat(actual_pkg_root)
        release_info = {
            "release_id": None,
            "commit": None,
            "package_root": str(actual_pkg_root),
            "st_dev": st.st_dev,
            "st_ino": st.st_ino,
        }

    resolved_pack = (
        Path(pack_dir).resolve()
        if pack_dir is not None
        else (actual_pkg_root / "lesson_packs").resolve()
    )
    resolved_pool = (
        Path(pool_path).resolve()
        if pool_path is not None
        else (actual_pkg_root / "sigint101" / "exam_data" / "technician-2026-2030.json").resolve()
    )
    if require_release_manifest and not resolved_pack.is_relative_to(actual_pkg_root):
        raise ValidationError("loaded lesson pack directory lies outside the release root")
    if require_release_manifest and not resolved_pool.is_relative_to(actual_pkg_root):
        raise ValidationError("loaded exam pool lies outside the release root")
    pack_info = _path_identity(resolved_pack) if resolved_pack.is_dir() else None
    pool_info = _path_identity(resolved_pool) if resolved_pool.is_file() else None

    gen_info = read_generation_marker(data_dir)
    prog_id = open_sqlite_identity(progress._conn)
    exam_id = open_sqlite_identity(exam_store._conn)

    resolved_data = Path(data_dir).resolve()
    for name, db_id, filename in (
        ("progress", prog_id, "progress.db"),
        ("exam", exam_id, "exam.db"),
    ):
        expected_file = (resolved_data / filename).resolve()
        if not expected_file.is_file():
            raise ValidationError(f"expected database file missing: {filename}")
        exp_st = os.stat(expected_file)
        if (db_id["st_dev"], db_id["st_ino"]) != (exp_st.st_dev, exp_st.st_ino):
            raise ValidationError(
                f"open {name} database inode does not match data generation {resolved_data.name}"
            )

    return {
        "release": release_info,
        "pack": pack_info,
        "pool": pool_info,
        "generation": gen_info,
        "databases": {
            "progress": prog_id,
            "exam": exam_id,
        },
        "settings_fingerprint": settings_fingerprint,
    }


def verify_pair_attestation(
    attestation: dict,
    *,
    expected_release_id: str | None = None,
    expected_commit: str | None = None,
    expected_package_root: str | Path | None = None,
    expected_pack_dir: str | Path | None = None,
    expected_pool_path: str | Path | None = None,
    expected_generation_id: str | None = None,
    expected_data_dir: str | Path | None = None,
) -> None:
    """Verify a trial attestation against the exact expected release root, pack, pool, and DBs."""
    if not isinstance(attestation, dict):
        raise ValidationError("missing pair attestation payload")

    rel = attestation.get("release") or {}
    gen = attestation.get("generation") or {}
    dbs = attestation.get("databases") or {}

    if expected_release_id is not None and rel.get("release_id") != expected_release_id:
        raise ValidationError(
            f"release_id mismatch: attested {rel.get('release_id')!r}, "
            f"expected {expected_release_id!r}"
        )
    if expected_commit is not None and rel.get("commit") != expected_commit:
        raise ValidationError(
            f"commit mismatch: attested {rel.get('commit')!r}, expected {expected_commit!r}"
        )
    if expected_package_root is not None:
        exp_root = Path(expected_package_root).resolve()
        exp_st = os.stat(exp_root)
        if (
            rel.get("package_root") != str(exp_root)
            or rel.get("st_dev") != exp_st.st_dev
            or rel.get("st_ino") != exp_st.st_ino
        ):
            raise ValidationError("package root identity mismatch in attestation")

        exp_pack = (
            Path(expected_pack_dir).resolve()
            if expected_pack_dir is not None
            else (exp_root / "lesson_packs").resolve()
        )
        exp_pack_st = os.stat(exp_pack)
        pack_att = attestation.get("pack") or {}
        if (
            pack_att.get("path") != str(exp_pack)
            or pack_att.get("st_dev") != exp_pack_st.st_dev
            or pack_att.get("st_ino") != exp_pack_st.st_ino
        ):
            raise ValidationError("lesson pack identity mismatch in attestation")

        exp_pool = (
            Path(expected_pool_path).resolve()
            if expected_pool_path is not None
            else (exp_root / "sigint101" / "exam_data" / "technician-2026-2030.json").resolve()
        )
        exp_pool_st = os.stat(exp_pool)
        pool_att = attestation.get("pool") or {}
        if (
            pool_att.get("path") != str(exp_pool)
            or pool_att.get("st_dev") != exp_pool_st.st_dev
            or pool_att.get("st_ino") != exp_pool_st.st_ino
        ):
            raise ValidationError("exam pool identity mismatch in attestation")

    if expected_generation_id is not None and gen.get("generation_id") != expected_generation_id:
        raise ValidationError(
            f"generation_id mismatch: attested {gen.get('generation_id')!r}, "
            f"expected {expected_generation_id!r}"
        )

    prog_att = dbs.get("progress") or {}
    exam_att = dbs.get("exam") or {}
    if prog_att.get("user_version") != PROGRESS_SCHEMA_VERSION:
        raise ValidationError(
            f"progress schema head mismatch: {prog_att.get('user_version')} != "
            f"{PROGRESS_SCHEMA_VERSION}"
        )
    if exam_att.get("user_version") != EXAM_SCHEMA_VERSION:
        raise ValidationError(
            f"exam schema head mismatch: {exam_att.get('user_version')} != {EXAM_SCHEMA_VERSION}"
        )
    if prog_att.get("journal_mode") != "delete" or exam_att.get("journal_mode") != "delete":
        raise ValidationError("attested databases must be in journal_mode=delete")

    if expected_data_dir is not None:
        exp_data = Path(expected_data_dir).resolve()
        exp_data_st = os.stat(exp_data)
        if (
            gen.get("data_dir") != str(exp_data)
            or gen.get("st_dev") != exp_data_st.st_dev
            or gen.get("st_ino") != exp_data_st.st_ino
        ):
            raise ValidationError("data generation directory identity mismatch in attestation")
        for key, filename in (("progress", "progress.db"), ("exam", "exam.db")):
            actual = dbs.get(key) or {}
            exp_file = (exp_data / filename).resolve()
            exp_st = os.stat(exp_file)
            if (
                actual.get("path") != str(exp_file)
                or actual.get("st_dev") != exp_st.st_dev
                or actual.get("st_ino") != exp_st.st_ino
            ):
                raise ValidationError(f"open {key} database inode/path mismatch in attestation")


def validate_course_content(
    *,
    lessons: dict[int, Lesson],
    exam_pool: Pool | None,
    exam_disabled_reason: str | None,
    templates_dir: str | Path,
    required_lesson_ids: frozenset[int] | set[int] | None = None,
) -> list[str]:
    """Validate course packs, templates, and verified exam pool; return all error reasons."""
    errors: list[str] = []
    if not lessons:
        errors.append("lesson pack directory is empty")
    else:
        required = (
            SHIPPED_REQUIRED_LESSONS
            if required_lesson_ids is None
            else frozenset(required_lesson_ids)
        )
        missing = sorted(required - set(lessons.keys()))
        if missing:
            errors.append(
                "missing required lesson packs: " + ", ".join(f"lesson {i}" for i in missing)
            )
        for lid in sorted(lessons):
            if unit_for_lesson(lid) is None:
                errors.append(f"lesson {lid} is not placed in any curriculum unit")

    tpl_path = Path(templates_dir)
    if not tpl_path.is_dir():
        errors.append("templates directory is missing")
    else:
        env = Environment(loader=FileSystemLoader(str(tpl_path)))
        for name in REQUIRED_TEMPLATES:
            if not (tpl_path / name).is_file():
                errors.append(f"missing required template: {name}")
                continue
            try:
                env.get_template(name)
            except TemplateSyntaxError as exc:
                errors.append(f"broken template {name}: {exc}")

    if exam_pool is None or exam_disabled_reason is not None:
        detail = exam_disabled_reason or "pool not loaded"
        errors.append(f"exam pool unavailable: {detail}")
    else:
        try:
            exam_pool.verify()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"exam pool failed verification: {exc}")

    return errors


def validate_saved_state(
    *,
    lessons: dict[int, Lesson],
    exam_pool: Pool | None,
    progress: Progress,
    exam_store: ExamStore,
    retired_out: list[dict] | None = None,
) -> list[str]:
    """Verify every persisted reference in progress.db and exam.db against the loaded course.

    Saved answers named in `RETIRED_ANSWER_KEYS` that the loaded lesson pack no longer offers are
    recorded in `retired_out` (when given) instead of failing readiness. Saved stages named in an
    active `STAGE_LAYOUT_MIGRATIONS` transition on an unmigrated store are accepted within their
    source layout's index range without modifying the store.
    """
    errors: list[str] = []
    known_instruments = {inst.key for inst in INSTRUMENTS}

    with progress._lock:
        p_conn = progress._conn
        for row in p_conn.execute("SELECT lesson_id FROM progress ORDER BY lesson_id"):
            lid = row["lesson_id"]
            if lid not in lessons:
                if is_retired_lesson(lessons, lid):
                    if retired_out is not None:
                        retired_out.append({"lesson_id": lid, "kind": "progress"})
                else:
                    errors.append(f"progress references unknown lesson_id {lid}")

        layout_prefix = f"{STAGE_LAYOUT_PLACE_PREFIX}:"
        layout_places = {
            row["name"]: row["value"]
            for row in p_conn.execute(
                "SELECT name, value FROM places WHERE substr(name, 1, ?) = ?",
                (len(layout_prefix), layout_prefix),
            )
        }
        for row in p_conn.execute(
            "SELECT lesson_id, stage, furthest FROM stages ORDER BY lesson_id"
        ):
            lid, stage, furthest = row["lesson_id"], row["stage"], row["furthest"]
            lesson = lessons.get(lid)
            if lesson is None:
                if is_retired_lesson(lessons, lid):
                    if retired_out is not None:
                        retired_out.append({"lesson_id": lid, "kind": "stages"})
                else:
                    errors.append(f"stages references unknown lesson_id {lid}")
                continue
            order = lesson.stage_order
            max_index = len(order)
            if stage not in order:
                spec = stage_layout_migration(lesson)
                if (
                    is_retired_stage(lesson, stage)
                    and spec is not None
                    and layout_places.get(stage_layout_place_key(lid)) != spec["target_layout"]
                ):
                    max_index = len(spec["from_order"])
                else:
                    errors.append(f"stages for lesson {lid} references unknown stage {stage!r}")
            if not isinstance(furthest, int) or furthest < 0 or furthest >= max_index:
                errors.append(
                    f"stages for lesson {lid} has out-of-range furthest index {furthest!r}"
                )

        for row in p_conn.execute(
            "SELECT lesson_id, kind, body FROM responses ORDER BY lesson_id, kind"
        ):
            lid, kind, body = row["lesson_id"], row["kind"], row["body"]
            lesson = lessons.get(lid)
            if lesson is None:
                if is_retired_lesson(lessons, lid):
                    if retired_out is not None:
                        retired_out.append({"lesson_id": lid, "kind": kind, "key": body})
                else:
                    errors.append(f"responses ({kind}) references unknown lesson_id {lid}")
                continue
            if kind in (PREDICTION, PREDICTION_AFTER_REVEAL):
                if not str(body or "").strip():
                    errors.append(f"responses {kind} for lesson {lid} is blank")
                elif lesson.choices:
                    valid_keys = {c["key"] for c in lesson.choices}
                    if body not in valid_keys:
                        if is_retired_answer(lesson, kind, body):
                            if retired_out is not None:
                                retired_out.append(
                                    {"lesson_id": lid, "kind": kind, "key": body}
                                )
                        else:
                            errors.append(
                                f"responses {kind} for lesson {lid} has unknown choice {body!r}"
                            )
            elif kind in (CHECK, CHECK_RETRY):
                if not lesson.check or CHECK_STAGE not in lesson.stage_order:
                    errors.append(f"responses {kind} for lesson {lid}, but lesson has no check")
                else:
                    valid_check = {c["key"] for c in lesson.check["choices"]}
                    if body not in valid_check:
                        if is_retired_answer(lesson, kind, body):
                            if retired_out is not None:
                                retired_out.append(
                                    {"lesson_id": lid, "kind": kind, "key": body}
                                )
                        else:
                            errors.append(
                                f"responses {kind} for lesson {lid} has unknown choice {body!r}"
                            )
            else:
                errors.append(f"responses for lesson {lid} has unknown kind {kind!r}")

        for row in p_conn.execute(
            "SELECT lesson_id, card_key, choice FROM sort_answers ORDER BY lesson_id, card_key"
        ):
            lid, card_key, choice = row["lesson_id"], row["card_key"], row["choice"]
            lesson = lessons.get(lid)
            if lesson is None:
                if is_retired_lesson(lessons, lid):
                    if retired_out is not None:
                        retired_out.append(
                            {"lesson_id": lid, "kind": "sort_answers", "key": card_key}
                        )
                else:
                    errors.append(f"sort_answers references unknown lesson_id {lid}")
                continue
            if not lesson.sort:
                errors.append(f"sort_answers for lesson {lid}, but lesson has no sort deck")
                continue
            valid_cards = {card["key"] for card in lesson.sort}
            if card_key not in valid_cards:
                errors.append(
                    f"sort_answers for lesson {lid} references unknown card_key {card_key!r}"
                )
            if choice not in SORT_ANSWERS:
                errors.append(
                    f"sort_answers for lesson {lid} card {card_key!r} has invalid choice {choice!r}"
                )

        for row in p_conn.execute("SELECT lesson_id FROM retrieval ORDER BY lesson_id"):
            lid = row["lesson_id"]
            if lid not in lessons:
                if is_retired_lesson(lessons, lid):
                    if retired_out is not None:
                        retired_out.append({"lesson_id": lid, "kind": "retrieval"})
                else:
                    errors.append(f"retrieval references unknown lesson_id {lid}")

        for row in p_conn.execute("SELECT name, value FROM places ORDER BY name"):
            name, value = row["name"], row["value"]
            if name == "rack" and value not in known_instruments:
                errors.append(f"places rack references unknown instrument {value!r}")

    with exam_store._lock:
        e_conn = exam_store._conn
        for row in e_conn.execute("SELECT question_id, box FROM srs ORDER BY question_id"):
            qid, box = row["question_id"], row["box"]
            if exam_pool is not None and exam_pool.get(qid) is None:
                errors.append(f"exam srs references unknown question_id {qid!r}")
            if not isinstance(box, int) or box < 1 or box > LEITNER_BOXES:
                errors.append(f"exam srs for {qid!r} has invalid box {box!r}")

        for row in e_conn.execute("SELECT id, question_ids, answers, skipped FROM sim ORDER BY id"):
            try:
                qids = json.loads(row["question_ids"])
                answers = json.loads(row["answers"])
                skipped = json.loads(row["skipped"])
            except (ValueError, TypeError) as exc:
                errors.append(f"exam sim row {row['id']} contains invalid JSON: {exc}")
                continue
            if not isinstance(qids, list) or not all(isinstance(q, str) and q for q in qids):
                errors.append(f"exam sim row {row['id']} has malformed question_ids")
                continue
            if not isinstance(answers, dict):
                errors.append(f"exam sim row {row['id']} has malformed answers")
                continue
            if not isinstance(skipped, list) or not all(isinstance(q, str) for q in skipped):
                errors.append(f"exam sim row {row['id']} has malformed skipped list")
                continue

            qid_set = set(qids)
            for qid in qids:
                if exam_pool is not None and exam_pool.get(qid) is None:
                    errors.append(f"exam sim question_ids references unknown question {qid!r}")
            for qid, choice in answers.items():
                if qid not in qid_set:
                    errors.append(f"exam sim answer references off-sheet question {qid!r}")
                    continue
                if exam_pool is not None:
                    q = exam_pool.get(qid)
                    if q is None:
                        errors.append(f"exam sim answer references unknown question {qid!r}")
                    elif choice not in q.options:
                        errors.append(
                            f"exam sim answer for {qid!r} has invalid option {choice!r}"
                        )
            for qid in skipped:
                if qid not in qid_set:
                    errors.append(f"exam sim skipped references off-sheet question {qid!r}")
                elif exam_pool is not None and exam_pool.get(qid) is None:
                    errors.append(f"exam sim skipped references unknown question {qid!r}")

    return errors
