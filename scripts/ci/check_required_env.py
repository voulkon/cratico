#!/usr/bin/env python3
"""List and validate variables required by the production Compose files."""

import argparse
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_COMPOSE = [
    "docker-compose.prod.yml",
    "docker-compose.prod-no-db.yml",
]

REQUIRED_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?\?[^}]*\}")
WEAK_VALUES = {
    "",
    "admin",
    "admin:admin",
    "changeme",
    "ci:ci",
    "cratico_password",
    "guest",
    "guest:guest",
    "pass",
    "password",
    "postgres",
    "secret",
    "user:password",
}


def _load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :]
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _required_vars(compose_paths: list[Path]) -> dict[str, list[str]]:
    required: dict[str, list[str]] = {}
    for path in compose_paths:
        text = path.read_text(encoding="utf-8")
        for match in REQUIRED_RE.finditer(text):
            name = match.group(1)
            required.setdefault(name, [])
            source = str(path.relative_to(REPO_ROOT))
            if source not in required[name]:
                required[name].append(source)
    return required


def _is_weak_secret(name: str, value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in WEAK_VALUES:
        return True
    if value.strip().startswith("<") and value.strip().endswith(">"):
        return True
    if name == "RABBITMQ_USER" and lowered == "guest":
        return True
    return False


def _is_secret_name(name: str) -> bool:
    return any(token in name for token in ("PASSWORD", "SECRET", "AUTH", "KEY"))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "List variables required by production Compose interpolation and "
            "fail when an env file leaves them empty or at a weak default."
        )
    )
    parser.add_argument(
        "env_file",
        nargs="?",
        type=Path,
        help="env file to check; when omitted, the current process env is used",
    )
    parser.add_argument(
        "--compose",
        action="append",
        type=Path,
        help="compose file to inspect (repeatable; defaults to both prod files)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="only print the required variables and exit",
    )
    args = parser.parse_args()

    raw_paths = args.compose or [REPO_ROOT / name for name in DEFAULT_COMPOSE]
    compose_paths: list[Path] = []
    for path in raw_paths:
        resolved = path if path.is_absolute() else REPO_ROOT / path
        if not resolved.exists():
            print(f"ERROR: compose file not found: {resolved}", file=sys.stderr)
            return 2
        compose_paths.append(resolved.resolve())

    required = _required_vars(compose_paths)

    if args.list:
        for name in sorted(required):
            print(f"{name}\t{', '.join(required[name])}")
        return 0

    if args.env_file:
        if not args.env_file.exists():
            print(f"ERROR: env file not found: {args.env_file}", file=sys.stderr)
            return 2
        values = _load_env_file(args.env_file)
    else:
        values = dict(os.environ)

    errors: list[str] = []
    for name in sorted(required):
        value = values.get(name)
        if value is None or not value.strip():
            errors.append(f"{name}: missing or empty")
            continue
        if _is_secret_name(name) and _is_weak_secret(name, value):
            errors.append(f"{name}: weak or placeholder value")
        elif name == "FLOWER_BASIC_AUTH":
            user, sep, password = value.partition(":")
            if not sep or not user.strip() or not password.strip():
                errors.append(
                    f"{name}: must be username:password with both parts set"
                )
            elif password.strip().lower() in WEAK_VALUES:
                errors.append(f"{name}: weak or placeholder password")
        elif name == "RABBITMQ_USER" and _is_weak_secret(name, value):
            errors.append(f"{name}: weak value 'guest'")

    if errors:
        print("Required environment check FAILED:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print(f"OK: {len(required)} required variables are set.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
