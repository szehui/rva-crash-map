#!/usr/bin/env python3
"""Cap SKILL.md's ## Status section at the last KEEP entries.

SKILL.md is injected into every run, so history kept inline is paid for on every
run. This moves everything older than the last KEEP entries to
references/run-log.md, verbatim, and leaves SKILL.md's Status section small.

An "entry" starts with a date bullet (`- YYYY-MM-DD ...`); its indented
continuation lines travel with it. Sub-bullets must never be treated as entry
starts, or the trim can orphan half an entry.

Idempotent: safe to run every night, and a no-op when there is nothing to trim.
"""
import datetime
import os
import re

SKILL = os.path.expanduser(
    "~/.hermes/skills/research/rva-crash-tracker/SKILL.md")
RUNLOG = os.path.expanduser(
    "~/.hermes/skills/research/rva-crash-tracker/references/run-log.md")
KEEP = 4
ENTRY = re.compile(r"^- \d{4}-\d{2}-\d{2}")


def main():
    lines = open(SKILL).read().split("\n")
    try:
        st = lines.index("## Status")
    except ValueError:
        print("no ## Status section; nothing to do")
        return
    end = next((i for i in range(st + 1, len(lines))
                if lines[i].startswith("## ")), len(lines))
    block = lines[st + 1:end]

    starts = [i for i, l in enumerate(block) if ENTRY.match(l)]
    if len(starts) <= KEEP:
        print(f"no trim needed ({len(starts)} entries)")
        return

    header = block[:starts[0]]
    bounds = starts + [len(block)]
    entries = [block[bounds[k]:bounds[k + 1]] for k in range(len(starts))]

    archive, keep = entries[:-KEEP], entries[-KEEP:]
    flat_archive = [l for e in archive for l in e]
    flat_keep = [l for e in keep for l in e]
    while flat_archive and not flat_archive[-1].strip():
        flat_archive.pop()
    while flat_keep and not flat_keep[-1].strip():
        flat_keep.pop()

    today = datetime.date.today().isoformat()
    note = (f"Archived from SKILL.md on {today} (auto-cap: last {KEEP} entries "
            f"kept inline). Newest entries live in SKILL.md `## Status`.\n\n")

    runlog = open(RUNLOG).read()
    pos = runlog.find("\n- ")
    if pos < 0:
        pos = len(runlog)
    open(RUNLOG, "w").write(
        runlog[:pos] + note + "\n".join(flat_archive) + "\n" + runlog[pos:])

    new_block = header + flat_keep
    open(SKILL, "w").write(
        "\n".join(lines[:st + 1] + new_block + [""] + lines[end:]))

    print(f"trimmed: kept {KEEP} entries, archived {len(archive)} to run-log.md")


if __name__ == "__main__":
    main()
