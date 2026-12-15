#!/usr/bin/env python3
"""task_terms.py: draft the task's banned-words list at kick-off (spec §5, AM-09).

    python3 factory/task_terms.py --task task.md --out factory/banned_words.task.txt \\
        [--repo .] [--ref HEAD] [--min-len 4] [--min-count 2]

Reads the published task and proposes the words that would mark factory text as written
for this task: code-like tokens (`quoted`, snake_case, camelCase, kebab-case, dotted.names,
/paths, ALL_CAPS, letter-digit mixes) and plain words the task repeats. A word is proposed
only if the factory's own seed files (SEED_MANIFEST at --ref) do not already use it, so the
list never flags generic vocabulary, and `lint_mandates.py` and `seed_export.py` stay green
with it by construction.

The output is a DRAFT for a human to review: delete what is generic, add what is missed.
It is written only where git ignores it (the list holds task words and must never be
committed); otherwise the script refuses. Terms are never printed, only counted.

Exit codes: 0 written, 3 usage or I/O error (including a path git would not ignore).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cleanroom_common as cc  # noqa: E402
import seed_export  # noqa: E402

# Everyday and requirements-speak words that are never task-specific on their own.
COMMON = set("""
about above accept accepted across action actions active actual add added adding after again against all allow
allowed along already also always among amount and another answer answers any anyone anything appear apply are
area around array ask asked at attempt available back based basic be because become been before begin being below
best better between both bring build built but by call called can cannot case cases change changed changes check
checked clear client clients close code come common complete completed contain contains content correct could
count create created current data date default define defined delete describe different does done down during
each early either else empty end enough ensure entry equal error errors even event events every example exist
exists expect expected fail failed failure false field fields file files find first following for form format
found from full get give given good group handle has have having help here high how however identifier if
include included includes information input inside instead into invalid is item items its just keep key keys kind
know last later least left less level like limit limits line list listed load long look made make makes many
match may means message messages might milestone milestones minimum missing mode more most must name names
need needed needs never new next none not note nothing now number numbers object of off old on once one only
open option optional options or order other others otherwise out output over own page part pass per place
point possible previous process provide provided public rather read reading reason receive record records
refuse refused request requests require required requirement requirements response result results return
returns right rule rules run running same save says second see send sent separate server service set several
shall should show shown side simple since single size small some someone something soon state stated states
status still store stored such support supported sure system take task tell than that the their them then there
these they thing this those three through time times title to together too total true try two type types under
unique unless until update updated upon use used user users using valid value values version very via view want
was way ways well were what when where whether which while who whole why will with within without work works
would write written wrong yes yet you your
""".split())

_BACKTICK = re.compile(r"`([^`\n]{2,60})`")
_EDGE_PUNCT = ",.;:!?()[]{}<>'\"“”‘’"
_QUOTED = re.compile(r"[\"“]([A-Za-z][\w .:/-]{1,40})[\"”]")
_CODE_LIKE = [
    re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b"),                 # snake_case
    re.compile(r"\b[a-z]+(?:[A-Z][a-z0-9]+)+\b"),                     # camelCase
    re.compile(r"\b(?:[A-Z][a-z0-9]+){2,}\b"),                        # PascalCase
    re.compile(r"\b[a-z][a-z0-9]*(?:-[a-z0-9]+)+\b"),                 # kebab-case
    re.compile(r"\b[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)+\b"),               # dotted.names
    re.compile(r"(?<![\w/])/[a-z0-9_{}:-]+(?:/[a-z0-9_{}:.-]+)*"),    # /paths
    re.compile(r"\b[A-Z][A-Z0-9_]{2,}\b"),                            # ALL_CAPS
    re.compile(r"\b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9]{3,}\b"),  # letter-digit mixes
]
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*[A-Za-z]")
_NAME = re.compile(r"(?<![\w-])([A-Z][a-z]{2,})(?![\w-])")  # a capitalised word: a name if not starting a sentence
_REQ_ID = re.compile(r"^[A-Z]{1,3}-?\d+(?:\.\d+)*$")  # requirement ids like R-1.2 are structure, not vocabulary


def seed_vocabulary(repo: Path, ref: str) -> tuple[set[str], set[str]]:
    """(vocabulary of the seed's own files, vocabulary of its test files), lower case.

    Test files do not make a word generic: their fixtures are made-up tasks. A proposed
    term that also occurs in a test file is written commented out, for a human to decide
    (seed_export.py would flag it in the test file)."""
    own, tests = seed_texts(repo, ref)

    def vocab(texts: list[str]) -> set[str]:
        joined = "\n".join(texts)
        return {w.lower() for w in re.findall(r"[\w./-]+", joined)} | {w.lower() for w in _WORD.findall(joined)}

    return vocab(own), vocab(tests)


def seed_texts(repo: Path, ref: str) -> tuple[list[str], list[str]]:
    """(texts of the seed's own files, texts of its test files) as exported from ref."""
    own, tests = [], []
    with tempfile.TemporaryDirectory() as tmp:
        seed_export.export(repo, ref, Path(tmp))
        for f in Path(tmp).rglob("*"):
            if f.is_file():
                data = f.read_bytes()
                if b"\x00" not in data[:8192]:
                    rel = f.relative_to(tmp).as_posix()
                    (tests if "/tests/" in f"/{rel}" else own).append(data.decode("utf-8", errors="replace"))
    return own, tests


def in_seed(term: str, seed_text_words: set[str]) -> bool:
    if term.lower() in seed_text_words:
        return True
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", term) if p]
    # a compound is generic only if it is literally present; its parts may be generic on their own
    return False if len(parts) > 1 else term.lower() in seed_text_words


def candidates(task: str, vocab: set[str], min_len: int, min_count: int) -> tuple[list[str], list[str]]:
    code: Counter = Counter()
    for rx in (_BACKTICK, _QUOTED):
        for m in rx.finditer(task):
            # `, then` or `(a)` is punctuation around words, not a name: keep the words
            t = m.group(1).strip().strip(_EDGE_PUNCT).strip()
            if t and (t[0].isalnum() or t[0] in "/_") and re.search(r"[A-Za-z]", t):
                code[t] += 1
    for rx in _CODE_LIKE:
        for m in rx.finditer(task):
            code[m.group(0)] += 1
    code_terms = sorted({t for t in code
                         if len(t) >= 3 and not _REQ_ID.match(t) and t.lower() not in COMMON and not in_seed(t, vocab)},
                        key=str.lower)
    code_lower = {t.lower() for t in code_terms}
    # Plain words: count singular, plural and possessive together; list every form seen,
    # because a banned "item" does not match "items" (whole-word matching).
    forms: dict[str, set[str]] = {}
    counts: Counter = Counter()
    for w in _WORD.findall(task):
        w = re.sub(r"'s$", "", w.lower())
        stem = w[:-1] if w.endswith("s") and len(w) > 4 and not w.endswith("ss") else w
        forms.setdefault(stem, set()).add(w)
        counts[stem] += 1
    names = {m.group(1).lower() for m in _NAME.finditer(task) if not _sentence_start(task, m.start(1))}
    plain = set()
    for stem, seen in forms.items():
        surface = seen | {stem}
        if any(f in vocab or f in COMMON or f in code_lower for f in surface):
            continue  # the factory already uses some form of it: generic
        if len(stem) < min_len:
            continue
        if counts[stem] >= min_count or surface & names:
            plain |= seen
    return code_terms, sorted(plain)


def _sentence_start(text: str, i: int) -> bool:
    j = i - 1
    while j >= 0 and text[j] in " \t":
        j -= 1
    return j < 0 or text[j] in ".!?\n-*>|("


def ensure_ignored(out: Path) -> None:
    out = out.resolve()
    top = subprocess.run(["git", "-C", str(out.parent), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True)
    if top.returncode != 0:
        return  # outside any git repository: nothing can commit it by accident
    p = subprocess.run(["git", "-C", top.stdout.strip(), "check-ignore", "-q", str(out)], capture_output=True)
    if p.returncode != 0:
        raise cc.CliError(f"{out} is not ignored by git; task words must never be committed")


def main(argv: list[str] | None = None) -> int:
    ap = cc.Parser(description="Draft the task's banned-words list.")
    ap.add_argument("--task", required=True, type=Path, help="the published task text")
    ap.add_argument("--out", required=True, type=Path, help="normally factory/banned_words.task.txt (gitignored)")
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument("--ref", default="HEAD", help="factory ref whose seed files define generic vocabulary")
    ap.add_argument("--min-len", type=int, default=4)
    ap.add_argument("--min-count", type=int, default=2, help="how often a plain word must recur to be proposed")
    ap.add_argument("--vocabulary", type=Path, action="append", default=[],
                    help="an organizer's term list (a JSON array of strings); every term is added, unfiltered")
    args = ap.parse_args(argv)
    official: list[str] = []
    for vf in args.vocabulary:
        try:
            terms = json.loads(cc.read_text(vf))
        except ValueError as exc:
            raise cc.CliError(f"{vf} is not JSON: {exc}") from exc
        if not isinstance(terms, list) or not all(isinstance(t, str) and t.strip() for t in terms):
            raise cc.CliError(f"{vf} must be a JSON array of non-empty strings")
        official += [t.strip() for t in terms]

    task = cc.read_text(args.task)
    if not task.strip():
        raise cc.CliError(f"{args.task} is empty")
    ensure_ignored(args.out)
    vocab, test_vocab = seed_vocabulary(args.repo.resolve(), args.ref)
    code_terms, plain = candidates(task, vocab, args.min_len, args.min_count)
    # Final pass with the matching seed_export.py and lint_mandates.py use (whole word, any case),
    # which the token sets above approximate: a term the factory's own files contain is generic.
    own_texts, test_texts = seed_texts(args.repo.resolve(), args.ref)
    own_text, test_text = "\n".join(own_texts), "\n".join(test_texts)

    def found(term: str, text: str) -> bool:
        return re.search(r"(?<![\w])" + re.escape(term) + r"(?![\w])", text, re.IGNORECASE) is not None

    code_terms = [t for t in code_terms if not found(t, own_text)]
    plain = [t for t in plain if not found(t, own_text)]
    in_tests = {t for t in code_terms + plain if t.lower() in test_vocab or found(t, test_text)}

    lines = ["# DRAFT task banned words, generated by factory/task_terms.py from the published task.",
             "# Review every line: delete generic words, add task nouns the script missed.",
             "# Never commit this file. Format as factory/banned_words.txt.", "",
             "# --- code-like tokens (identifiers, paths, quoted names)"]
    def entry(t: str) -> str:
        line = t if re.fullmatch(r"[\w .-]+", t) else "re:" + re.escape(t)
        return f"# {line}    <- also in a factory test file: uncomment only if you change that test" \
            if t in in_tests else line

    lines += [entry(t) for t in code_terms]
    lines += ["", f"# --- names, and words the task repeats ({args.min_count}+ times), that the factory never uses"]
    lines += [entry(t) for t in plain]
    in_factory: list[str] = []
    if official:
        drafted = {t.lower() for t in code_terms + plain}
        extra = sorted({t for t in official if t.lower() not in drafted}, key=str.lower)
        seed_text = own_text + "\n" + test_text
        lines += ["", "# --- the organizers' own list (authoritative: they audit against it); never delete these"]
        for t in extra:
            line = t if re.fullmatch(r"[\w .-]+", t) else "re:" + re.escape(t)
            if re.search(r"(?<![\w])" + re.escape(t) + r"(?![\w])", seed_text, re.IGNORECASE):
                # The factory's own code used it before the task existed (a regex fragment, say):
                # it is not task vocabulary there. Keep the mandates free of it by hand.
                in_factory.append(t)
                lines.append(f"# {line}    <- organizers' list, but already in factory code: check mandates by hand")
            else:
                lines.append(line)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n")
    cc.summary(f"TERMS WRITTEN code_like={len(code_terms)} repeated={len(plain)} official={len(official)} "
               f"official_in_factory={len(in_factory)} "
               f"in_tests={len(in_tests)} "
               f"out={args.out} (draft: review it)")
    return cc.EXIT_OK


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
