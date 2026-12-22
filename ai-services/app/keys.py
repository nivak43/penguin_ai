"""Manage API keys for websites using @penguinai/ai-assistant. Keys are kept in MongoDB when
MONGODB_URI is set in ai-services/.env, otherwise in keys.json.
  python -m app.keys create "Acme Farms" [--nickname acme-prod] [--rate 30]   prints the key once
  python -m app.keys list
  python -m app.keys revoke <id or nickname>
  python -m app.keys rename <id or nickname> <new nickname>      (--clear removes the nickname)
  python -m app.keys import [path/to/keys.json]                  copies keys.json into MongoDB"""
import argparse
import asyncio
import os
import re
import sys
from pathlib import Path

from .api_keys import open_keys, read_keys
from .env import ROOT, load_env_file


def label(record: dict) -> str:
    return f"{record['nickname']} ({record['id']})" if record.get("nickname") else record["id"]


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.keys", description="Manage API keys for customer websites.")
    sub = p.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="create a key and print it once")
    create.add_argument("name", nargs="+", help="who the key is for")
    create.add_argument("--nickname", help="short handle for list, revoke and rename")
    create.add_argument("--rate", help="requests per minute (default 30)")
    sub.add_parser("list", help="list keys")
    revoke = sub.add_parser("revoke", help="revoke a key")
    revoke.add_argument("ref", help="key id or nickname")
    rename = sub.add_parser("rename", help="change or clear a key's nickname")
    rename.add_argument("ref", help="key id or nickname")
    rename.add_argument("nickname", nargs="*", help="the new nickname")
    rename.add_argument("--clear", action="store_true", help="remove the nickname")
    imp = sub.add_parser("import", help="copy keys.json into MongoDB")
    imp.add_argument("file", nargs="?", help="path to keys.json (default ai-services/keys.json)")
    return p


async def run(args: argparse.Namespace) -> None:
    keys = open_keys(os.environ)
    try:
        if args.command == "create":
            key, record = await keys.create(" ".join(args.name), args.nickname, args.rate)
            print(f'Created key {label(record)} for "{record["name"]}" ({record["rateLimitPerMinute"]} requests/minute) in {keys.where}.')
            print("\nGive this key to the customer. It is shown only once:\n")
            print(f"  {key}\n")
        elif args.command == "list":
            listed = await keys.list()
            if not listed:
                print(f"No keys yet in {keys.where}.")
            for k in listed:
                state = f"revoked {k['revokedAt']}" if k.get("revokedAt") else "active"
                used = f"last used {k['lastUsedAt']}" if k.get("lastUsedAt") else "never used"
                print(f"{k['id']}  {k.get('nickname') or '-'}  {k['name']}  {k['rateLimitPerMinute']}/min  created {k['createdAt']}  {used}  {state}")
        elif args.command == "revoke":
            record = await keys.revoke(args.ref)
            print(f'Revoked key {label(record)} ("{record["name"]}").')
        elif args.command == "rename":
            if not args.clear and not args.nickname:
                raise ValueError("Give the new nickname, or --clear to remove it")
            record = await keys.rename(args.ref, None if args.clear else " ".join(args.nickname))
            print(f'Key {record["id"]} is now "{record["nickname"]}".' if record.get("nickname") else f"Key {record['id']} has no nickname now.")
        elif args.command == "import":
            if keys.kind != "mongodb":
                raise ValueError("Set MONGODB_URI in ai-services/.env first: import copies keys.json into MongoDB")
            file = Path(args.file).resolve() if args.file else ROOT / "keys.json"
            records = read_keys(file)
            if not records:
                print(f"No keys in {file}.")
                return
            added, skipped = await keys.import_records(records)
            print(f"Copied {added} key(s) from {file} into {keys.where}.")
            for s in skipped:
                print(f"  skipped {s}")
            if added:
                print("Existing keys keep working. Once ai-services runs with MONGODB_URI, keys.json isn't used.")
    finally:
        await keys.close()


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    load_env_file()
    if "<db_password>" in (os.environ.get("MONGODB_URI") or ""):
        print("MONGODB_URI in ai-services/.env still has <db_password>: put your database user's password there", file=sys.stderr)
        return 1
    try:
        asyncio.run(run(args))
    except ValueError as err:
        print(err, file=sys.stderr)
        return 1
    except Exception as err:  # noqa: BLE001 - explain database problems in plain words
        message = str(err)
        if re.search(r"bad auth|authentication failed", message, re.I):
            print("MongoDB rejected the user name or password in MONGODB_URI.", file=sys.stderr)
        elif re.search(r"ENOTFOUND|querySrv|DNS|timed out|ServerSelectionTimeout|Connection refused|No servers", message, re.I):
            print("Couldn't reach MongoDB. Check MONGODB_URI, and in Atlas allow this machine's IP under Network Access.", file=sys.stderr)
            print(f"  ({message[:300]})", file=sys.stderr)
        else:
            print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
