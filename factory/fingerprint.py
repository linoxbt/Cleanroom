#!/usr/bin/env python3
"""fingerprint.py: the Examiner's export of salted 4-gram hashes (spec §7, AM-12).

    fingerprint.py export --probes ./probes --requirements req.md \
        --salt-env FP_SALT --out /factory/artifacts/fp/m1.bin

Tokenises every probe file and every probe file's relative path, takes all
4-grams, drops the grams that also occur in the requirements (so ordinary spec
language never triggers a false positive), and writes the sorted HMAC-SHA256
digests. It never writes or prints plaintext.

Exit codes: 0 written, 3 usage/IO error.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cleanroom_common as cc


def export(probes: Path, requirements_text: str, salt: bytes) -> tuple[set[bytes], int, int]:
    """Return (digests, probe_count, excluded_gram_count)."""
    req_grams = cc.gram_set(requirements_text)
    files = cc.iter_probe_files(probes)
    digests: set[bytes] = set()
    excluded: set[str] = set()
    for f in files:
        rel = f.relative_to(probes).as_posix()
        text = f.read_bytes().decode("utf-8", errors="replace")
        for doc in (rel, text):
            for g in cc.gram_set(doc):
                if g in req_grams:
                    excluded.add(g)
                else:
                    digests.add(cc.fp_digest(salt, g))
    return digests, len(files), len(excluded)


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="fingerprint.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export", help="write the fingerprint file for a probe directory")
    ex.add_argument("--probes", required=True, type=Path)
    ex.add_argument("--requirements", required=True, type=Path)
    ex.add_argument("--salt-env", default="FP_SALT", help="name of the env var holding the salt")
    ex.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    salt = cc.read_secret_env(args.salt_env)
    req = cc.read_text(args.requirements)
    if args.out.suffix != ".bin":
        raise cc.CliError("--out must end in .bin")
    digests, n_probes, n_excluded = export(args.probes, req, salt)
    if n_probes == 0:
        raise cc.CliError(f"no probe files under {args.probes}")
    count = cc.write_fp_file(args.out, digests)
    cc.summary(f"FINGERPRINT OK probes={n_probes} digests={count} "
               f"excluded_requirement_grams={n_excluded} out={args.out}")
    return cc.EXIT_OK


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
