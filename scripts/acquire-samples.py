"""Capture the bounded Raw-capture sample of one Source (or all) for offline Adapter runs.

Each Source's ``acquire.py`` fetches exact upstream bytes under ``<raw-root>/<source-id>/``
with a ``.capture.json`` sidecar per file, then writes the ``selection.json`` its Adapter
reads. An existing identical capture is reused; a changed one is an error, never overwritten.
Sources without ``acquire.py`` are not listed. An ``acquire.py`` that still raises
``NotImplementedError`` (a new Source's stub) is reported and the other Sources are acquired;
the script then exits with status 1.

    uv run python scripts/acquire-samples.py --source reddit
    uv run python scripts/acquire-samples.py --source all --contact-email you@ucsd.edu
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from worldreset.adapters.registry import acquire_function, package_name, source_ids


def main() -> None:
    with_acquire = sorted(source for source in source_ids() if acquire_function(source))
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", choices=[*with_acquire, "all"], required=True)
    parser.add_argument("--raw-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--contact-email",
                        help="address for the contact-bearing User-Agent some providers require "
                             "(defaults to git config user.email)")
    args = parser.parse_args()
    not_implemented = []
    for source_id in with_acquire if args.source == "all" else [args.source]:
        try:
            selection = acquire_function(source_id)(args.raw_root / source_id,
                                                    contact_email=args.contact_email)
        except NotImplementedError as error:
            # A stub must not stop the Sources after it; the exit status still says it failed.
            print(f"{source_id}: not acquired, its acquire.py is not written yet ({error}). Write it, "
                  f"or delete src/worldreset/adapters/{package_name(source_id)}/acquire.py if the "
                  "Source has no small sample to fetch.", file=sys.stderr)
            not_implemented.append(source_id)
            continue
        print(json.dumps({"source_id": source_id, "selection": selection}))
    if not_implemented:
        raise SystemExit(f"not acquired: {', '.join(not_implemented)}")


if __name__ == "__main__":
    main()
