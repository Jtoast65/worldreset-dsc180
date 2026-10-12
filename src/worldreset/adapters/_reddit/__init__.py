"""Code the two Reddit Sources share: ``reddit-submissions`` and ``reddit-comment-bundles``.

Both read the same Arctic Shift archive API pages, one kind each: submissions (``/api/posts``)
or comments (``/api/comments``). What they share lives here, so the two Sources cannot drift
apart on a rule:

- ``acquire.py``: capturing pages (the filtered copy without author fields, retries, pacing);
- ``selection.py``: the selection both read (subreddits and UTC days, or a list of parts);
- ``pages.py``: page names, the page-chain checks, the author filter and reading every page of
  each selected stream into items, with duplicate copies collapsed;
- ``items.py``: one archived item, its time rule, the gone rules and the payload allowlist.

Each Source turns the items into its own Records: one per submission, or comments bundled per
thread and UTC day. A package whose name starts with "_" is not a Source: the registry skips it
(``registry.specs``), and so does the package check of ``tests/adapters/test_registry.py``.
"""

from __future__ import annotations

# The license basis both Sources' Records carry: content written by Reddit users, obtained
# from the Arctic Shift archive, with no license stated anywhere in the chain (DATA-LICENSES.md).
LICENSE_TAG = "reddit-user-content:arctic-shift-archive:no-license-stated"
