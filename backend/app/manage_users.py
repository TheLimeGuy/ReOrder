"""CLI utility for managing ReOrder user accounts (`python -m app.manage_users`)."""

from __future__ import annotations

import argparse
import getpass
import sys

import app.db as db_module
from app.auth import (
    create_user,
    list_users,
    rotate_user_password,
    set_user_active,
)


def _prompt_password(confirm: bool = True) -> str:
    pw = getpass.getpass("Password: ")
    if confirm:
        pw2 = getpass.getpass("Confirm password: ")
        if pw != pw2:
            raise ValueError("Passwords do not match")
    return pw


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.manage_users",
        description="Manage ReOrder user accounts",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="Create a new user account")
    p_create.add_argument("username", help="Username")
    p_create.add_argument("--password", help="Password (prompts securely if omitted)")
    p_create.add_argument("--admin", action="store_true", help="Grant admin role")
    p_create.add_argument(
        "--inactive", action="store_true", help="Create account in disabled state"
    )

    p_rotate = sub.add_parser(
        "rotate",
        aliases=["set-password"],
        help="Rotate a user's password and revoke active sessions",
    )
    p_rotate.add_argument("username", help="Username")
    p_rotate.add_argument("--password", help="New password (prompts securely if omitted)")

    p_disable = sub.add_parser("disable", help="Disable a user account and revoke sessions")
    p_disable.add_argument("username", help="Username")

    p_enable = sub.add_parser("enable", help="Re-enable a disabled user account")
    p_enable.add_argument("username", help="Username")

    sub.add_parser("list", help="List existing user accounts")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    db_module.init_db()
    with db_module.SessionLocal() as db:
        try:
            if args.command == "create":
                password = (
                    args.password
                    if args.password is not None
                    else _prompt_password(confirm=True)
                )
                user = create_user(
                    db,
                    args.username,
                    password,
                    is_admin=bool(args.admin),
                    is_active=not bool(args.inactive),
                )
                print(
                    f"Created user '{user.username}' (admin={user.is_admin}, active={user.is_active})"
                )
                return 0

            if args.command in {"rotate", "set-password"}:
                password = (
                    args.password
                    if args.password is not None
                    else _prompt_password(confirm=True)
                )
                user = rotate_user_password(db, args.username, password)
                print(f"Rotated password and revoked active sessions for '{user.username}'")
                return 0

            if args.command == "disable":
                user = set_user_active(db, args.username, False)
                print(f"Disabled user '{user.username}' and revoked active sessions")
                return 0

            if args.command == "enable":
                user = set_user_active(db, args.username, True)
                print(f"Enabled user '{user.username}'")
                return 0

            if args.command == "list":
                users = list_users(db)
                if not users:
                    print("No users found.")
                    return 0
                for u in users:
                    role = "admin" if u.is_admin else "staff"
                    state = "active" if u.is_active else "disabled"
                    print(f"{u.id}\t{u.username}\t{role}\t{state}")
                return 0
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
