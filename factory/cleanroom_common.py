"""Shared definitions for every Cleanroom factory script.

Spec v1.1, AM-12. These functions are the single source of truth for:

- canonical JSON (what the warden stamp is computed over),
- whitespace normalisation (warden rule 2),
- tokenisation and 4-grams (fingerprints, warden rule 5, barrier_audit),
- fingerprint digests and the fingerprint file format,
- the sealed-set commit hash (envelope.py),
- probe header parsing,
- CLI conventions (exit codes, one-line summary first, argparse exiting 3).

No other script may re-implement any of these. If one of them changes, every
fingerprint file and sealed hash made before the change is invalid, so the
module carries a FORMAT_VERSION that is written into every artefact.

Standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Iterable, NoReturn

FORMAT_VERSION = "v1"

# Exit codes (docs/PHASES.md). argparse is overridden so usage errors are 3.
EXIT_OK = 0
EXIT_FAIL = 1
EXIT_BLOCK = 2
EXIT_USAGE = 3

MIN_SECRET_CHARS = 32
GRAM_SIZE = 4
DIGEST_SIZE = 32  # HMAC-SHA256

_TOKEN_SPLIT = re.compile(r"[^0-9a-z]+")
_WS = re.compile(r"\s+")


class CliError(Exception):
    """A usage or I/O problem. Scripts turn this into exit code 3."""


# --------------------------------------------------------------------------- CLI


class Parser(argparse.ArgumentParser):
    """ArgumentParser that exits with EXIT_USAGE (3) instead of argparse's 2.

    Exit 2 means BLOCK for the warden. A mistyped flag must never look like one.
    """

    def __init__(self, *args, **kwargs):
        # No abbreviated flags (`--ur` for `--url`): the audit reads commands by their flags,
        # so every script accepts each flag only as it is spelled on the command cards.
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:  # pragma: no cover - exercised via CLI tests
        self.print_usage(sys.stderr)
        print(f"{self.prog}: USAGE {message}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)


def summary(line: str) -> None:
    """Print the one-line summary that must come first in every script's output. Text from
    elsewhere in it (a tool's stderr) may hold line breaks: they are folded to ' | '."""
    print(one_line(line), flush=True)


def one_line(text: str) -> str:
    return " | ".join(part.strip() for part in re.split(r"[\r\n]+", text) if part.strip())


def run_main(main, argv: list[str] | None = None) -> int:
    """Run a script's main(argv) and map CliError / OSError to exit 3."""
    try:
        return int(main(argv))
    except CliError as exc:
        print(f"USAGE {exc}", file=sys.stdout)
        return EXIT_USAGE
    except OSError as exc:
        print(f"IO_ERROR {exc}", file=sys.stdout)
        return EXIT_USAGE


# ---------------------------------------------------------------------- secrets


def read_secret_env(name: str) -> bytes:
    """Return the secret held in environment variable `name`, as UTF-8 bytes.

    The value is never printed. Missing or short secrets are usage errors.
    """
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name or ""):
        raise CliError(f"invalid environment variable name: {name!r}")
    value = os.environ.get(name)
    if value is None or value == "":
        raise CliError(f"environment variable {name} is not set")
    value = value.strip()
    if len(value) < MIN_SECRET_CHARS:
        raise CliError(f"environment variable {name} is shorter than {MIN_SECRET_CHARS} characters")
    return value.encode("utf-8")


def hmac_hex(key: bytes, data: bytes) -> str:
    return hmac.new(key, data, hashlib.sha256).hexdigest()


# ------------------------------------------------------------------------- text


def canonical_json(obj) -> bytes:
    """AM-12: the only serialisation that is ever hashed or stamped."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def normalize_ws(text: str) -> str:
    """AM-12: collapse every whitespace run to one space and strip the ends."""
    return _WS.sub(" ", text).strip()


_DASHES = {"\u2212": "-", "\u2043": "-", "\ufe63": "-", "\uff0d": "-"}


# Characters that draw nothing but are not Cf/Mn: Hangul fillers (category Lo) and the braille
# blank (So). Dropped like the zero-width characters.
_BLANK_LETTERS = frozenset("\u115f\u1160\u3164\uffa0\u2800")


def fold(text: str) -> str:
    """Compatibility-normalise (NFKC), drop invisible characters, and unify dashes.

    Fullwidth and other look-alike forms become their ASCII forms; format characters
    (Unicode Cf: zero-width spaces, joiners) and combining marks left after NFKC (Mn:
    the grapheme joiner, variation selectors) are dropped, so none can split a word;
    every dash (Unicode Pd, the minus sign) becomes "-", so `P‐1‐3` reads as `P-1-3`.
    Neither can slip text past a fingerprint or a rule. ASCII text is unchanged, which
    keeps every fixed vector valid.
    """
    text = unicodedata.normalize("NFKC", text)
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Mn") or ch in _BLANK_LETTERS:
            continue
        out.append("-" if cat == "Pd" else _DASHES.get(ch, ch))
    return "".join(out)


def tokens(text: str) -> list[str]:
    """AM-12: fold, lower-case, split on anything that is not [0-9a-z]."""
    return [t for t in _TOKEN_SPLIT.split(fold(text).lower()) if t]


class DuplicateKeyError(ValueError):
    """A JSON object names the same key twice."""


def _no_duplicate_keys(pairs: list) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise DuplicateKeyError(f"duplicate key {k!r}")
        out[k] = v
    return out


SECRET_ENV_VARS = ("FP_SALT", "WARDEN_KEY")


def scrubbed_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """os.environ without the factory keys: for any child process that runs product code."""
    env = {k: v for k, v in os.environ.items() if k not in SECRET_ENV_VARS}
    env.update(extra or {})
    return env


# ------------------------------------------------------------ git on a seat's repo
#
# Another seat controls its repository's .git/config and hooks. Git run directly in that repo
# can execute programs it names (fsmonitor, hooks, clean/smudge filters, external diff), and
# those programs would run in a process that may hold the factory keys and can read this
# seat's files. So factory scripts never run git inside such a repo: they take a private mirror
# with `clone --mirror --no-local` (only upload-pack reads the source, and it honours no
# program-running setting from repository config) and run git on the mirror, whose config is
# their own, with the keys removed from the environment.

GIT_HARDEN = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
              "-c", "core.untrackedCache=false", "-c", "diff.external=", "-c", "protocol.allow=never",
              "-c", "protocol.file.allow=always")


def git_env() -> dict[str, str]:
    env = scrubbed_env({"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
                        "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"})
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
              "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
              "GIT_CONFIG_COUNT", "GIT_EXTERNAL_DIFF", "GIT_EXEC_PATH"):
        env.pop(k, None)
    return env


@contextlib.contextmanager
def repo_mirror(repo: Path | str):
    """Yield the path of a private bare mirror of `repo` (all refs, HEAD as in the source)."""
    src = Path(repo).resolve()
    if not src.exists():
        raise CliError(f"no repository at {repo}")
    refuse_risky_source(src)
    with tempfile.TemporaryDirectory(prefix="cr-mirror-") as tmp:
        dest = Path(tmp) / "mirror.git"
        p = subprocess.run(["git", *GIT_HARDEN, "clone", "--mirror", "--no-local", "--quiet",
                            str(src), str(dest)], capture_output=True, text=True, env=git_env())
        if p.returncode != 0:
            raise CliError(f"cannot read the repository {repo}: {p.stderr.strip()[:200]}")
        yield dest


_RISKY_CONFIG = re.compile(r"^\s*(?:\[\s*(?:include|includeIf)\b|(?:promisor|partialclonefilter|"
                           r"partialclone|worktreeconfig)\s*=)", re.I | re.M)


def refuse_risky_source(src: Path) -> None:
    """The mirror is read by a git that runs next to the keys, so a source repository whose own
    config pulls in other files or other remotes (include, partial clone, a promisor remote), or
    whose .git is a pointer elsewhere, is refused rather than read."""
    dot = src / ".git"
    if dot.is_file() or dot.is_symlink() or (dot / "commondir").exists() or (src / "commondir").exists():
        raise CliError(f"{src}: .git is a pointer, a link or a linked worktree; refusing to read it")
    gitdir = dot if dot.is_dir() else src
    for name in ("config", "config.worktree"):
        cfg = gitdir / name
        if cfg.is_symlink():
            raise CliError(f"{cfg} is a link; refusing to read the repository")
        if cfg.is_file() and _RISKY_CONFIG.search(cfg.read_text(errors="replace")):
            raise CliError(f"{cfg} uses include, partial clone or a promisor remote; refusing to read it")


def mirror_git(mirror: Path, *args: str, text: bool = True, input=None) -> subprocess.CompletedProcess:
    """Run git on a mirror from repo_mirror."""
    return subprocess.run(["git", "--git-dir", str(mirror), *GIT_HARDEN, *args], capture_output=True,
                          text=text, input=input, env=git_env())


def git_blob_id(data: bytes) -> str:
    """The id git gives this content as a blob (no filters), computed without running git."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def loads_strict(raw: str):
    """json.loads that refuses duplicate keys (a reader may see the first, a verifier the last)."""
    return json.loads(raw, object_pairs_hook=_no_duplicate_keys)


def strict_decoder() -> json.JSONDecoder:
    return json.JSONDecoder(object_pairs_hook=_no_duplicate_keys)


def grams(text: str, n: int = GRAM_SIZE) -> list[str]:
    """AM-12: consecutive n-token windows joined by one space (in order, with repeats)."""
    toks = tokens(text)
    return [" ".join(toks[i : i + n]) for i in range(len(toks) - n + 1)]


def gram_set(text: str, n: int = GRAM_SIZE) -> set[str]:
    return set(grams(text, n))


# ------------------------------------------------------------------ fingerprints


def fp_digest(salt: bytes, gram: str) -> bytes:
    """AM-12: HMAC-SHA256(key=FP_SALT, msg=gram), 32 bytes."""
    return hmac.new(salt, gram.encode("utf-8"), hashlib.sha256).digest()


def fingerprint_digests(salt: bytes, text: str, exclude: set[str]) -> set[bytes]:
    """Digests of every 4-gram of `text` that is not in `exclude`."""
    return {fp_digest(salt, g) for g in gram_set(text) if g not in exclude}


def write_fp_file(path: Path, digests: Iterable[bytes]) -> int:
    """Write sorted, de-duplicated 32-byte digests, no header. Returns the count.

    The write is atomic (temp file + rename) so a reader never sees half a file.
    """
    unique = sorted(set(digests))
    for d in unique:
        if len(d) != DIGEST_SIZE:
            raise ValueError("fingerprint digests must be 32 bytes")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(b"".join(unique))
    os.replace(tmp, path)
    return len(unique)


def read_fp_file(path: Path) -> set[bytes]:
    data = Path(path).read_bytes()
    if len(data) % DIGEST_SIZE:
        raise CliError(f"fingerprint file {path} is not a multiple of {DIGEST_SIZE} bytes")
    return {data[i : i + DIGEST_SIZE] for i in range(0, len(data), DIGEST_SIZE)}


def read_fp_dir(directory: Path) -> set[bytes]:
    """Union of every *.bin fingerprint file in a directory (not recursive)."""
    directory = Path(directory)
    if not directory.is_dir():
        raise CliError(f"fingerprint directory not found: {directory}")
    out: set[bytes] = set()
    for f in sorted(directory.glob("*.bin")):
        out |= read_fp_file(f)
    return out


# ----------------------------------------------------------------------- probes

_HEADER_LINE = re.compile(
    r"^\s*(?:#|//|--|;)?\s*(id|requirement|class|interpretation)\s*:\s*(.*?)\s*$"
)
PROBE_ID = re.compile(r"^P-\d+-\d+$")   # P-<milestone>-<seq> (probe guide): the only form rule 3 knows
HEADER_SCAN_LINES = 20


def parse_probe_header(text: str) -> dict[str, str]:
    """Parse the probe header (factory/probe-guide.md).

    Header lines may carry a comment marker (#, //, --, ;) so probe files stay
    valid source code. Only the first HEADER_SCAN_LINES lines are scanned.
    Raises CliError when `id` is missing or malformed.
    """
    header: dict[str, str] = {}
    for line in text.splitlines()[:HEADER_SCAN_LINES]:
        m = _HEADER_LINE.match(line)
        if m and m.group(1) not in header:
            header[m.group(1)] = m.group(2)
    if "id" not in header:
        raise NoProbeHeader("no probe header (no `id:` line)")
    pid = header["id"]
    if not PROBE_ID.match(pid):
        raise CliError(f"probe header has no valid id (got {pid!r})")
    return header


class NoProbeHeader(CliError):
    """A file under the probe directory with no `id:` line: a helper, fixture or index."""


def iter_probe_files(probes_dir: Path) -> list[Path]:
    """Regular files under probes_dir, sorted, skipping hidden files and directories."""
    probes_dir = Path(probes_dir)
    if not probes_dir.is_dir():
        raise CliError(f"probe directory not found: {probes_dir}")
    out = []
    for p in sorted(probes_dir.rglob("*")):
        rel = p.relative_to(probes_dir)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if p.is_symlink():
            raise CliError(f"symlink in probe directory: {rel}")
        if p.is_file():
            out.append(p)
    return out


# --------------------------------------------------------------- sealed commit


def format_ratio(ratio: float) -> str:
    if not 0.0 < ratio < 1.0:
        raise CliError(f"ratio must be between 0 and 1 (got {ratio})")
    return f"{ratio:.2f}"


def sealed_commit_hash(milestone: int, ratio: float, seed: int, entries: Iterable[tuple[str, bytes]],
                       helpers: dict[str, str] | None = None) -> str:
    """AM-12: SHA-256 over the envelope text, sealed probes in byte-order of id.

    entries: (probe_id, file_bytes) for every sealed probe.
    helpers: relative path -> sha256 of every non-probe file under the probe directory at
    commit time. With none, the text (and so the fixed vector) is exactly as before.
    """
    items = sorted(entries, key=lambda e: e[0].encode("ascii"))
    ids = [i for i, _ in items]
    if len(ids) != len(set(ids)):
        raise CliError("duplicate probe id in sealed set")
    lines = [f"cleanroom-envelope {FORMAT_VERSION}", f"milestone={int(milestone)}",
             f"ratio={format_ratio(ratio)}", f"seed={int(seed)}"]
    lines += [f"{pid} {hashlib.sha256(data).hexdigest()}" for pid, data in items]
    lines += [f"helper {rel} {digest}" for rel, digest in sorted((helpers or {}).items(),
                                                                key=lambda kv: kv[0].encode("utf-8"))]
    return hashlib.sha256(("\n".join(lines) + "\n").encode("utf-8")).hexdigest()


# --------------------------------------------------------------------- json io


def load_json_file(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CliError(f"{path}: invalid JSON ({exc.msg} at line {exc.lineno})") from exc


def read_text(path: Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise CliError(f"{path}: not UTF-8 text") from exc
