"""Code the two Indeed Hiring Lab Sources share (``indeed-hiring-lab-job-postings`` and
``indeed-hiring-lab-ai-tracker``): the first-parent walk of a GitHub repository's history
(``history.py``, used by both ``acquire.py``) and the Adapter that turns each commit's changed CSV
files into versions of their rows (``tracker.py``).

Indeed publishes both trackers only as CSV files in public GitHub repositories, rewritten in place
every week or month. The only record of what was public when is the repository's history: a
file's content at a commit on the default branch was public from the moment that commit reached
the branch. A package whose name starts with "_" is no Source (``adapters/registry.py``).
"""
