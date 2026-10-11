"""Small trusted CLI over the WorldReset HTTP API."""

from __future__ import annotations

import argparse
import asyncio
import json
import os

from worldreset.clients.http import WorldResetClient, WorldResetHTTPError


async def _run(args: argparse.Namespace) -> None:
    api_key = os.environ.get("WORLDRESET_API_KEY")
    if not api_key:
        raise SystemExit("Set WORLDRESET_API_KEY before using the client.")
    async with WorldResetClient(args.url, api_key) as client:
        if args.command == "browse":
            result = await client.list_records(
                source_id=args.source_id, as_of=args.as_of, limit=args.limit, cursor=args.cursor
            )
        else:
            result = await client.get_record(record_id=args.record_id, as_of=args.as_of)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Read time-gated WorldReset news over HTTP")
    parser.add_argument("--url", default="http://127.0.0.1:18780")
    commands = parser.add_subparsers(dest="command", required=True)
    browse = commands.add_parser("browse", help="Browse one dated Source")
    browse.add_argument("--source-id", required=True)
    browse.add_argument("--as-of", required=True, help="Timezone-aware ISO UTC instant")
    browse.add_argument("--limit", type=int, default=20)
    browse.add_argument("--cursor")
    get = commands.add_parser("get", help="Get a visible Record by ID")
    get.add_argument("--record-id", required=True)
    get.add_argument("--as-of", required=True, help="Timezone-aware ISO UTC instant")
    args = parser.parse_args()
    try:
        asyncio.run(_run(args))
    except WorldResetHTTPError as error:
        raise SystemExit(f"{error.code}: {error}") from error


if __name__ == "__main__":
    main()
