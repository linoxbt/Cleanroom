"""Phase 0: shared definitions (AM-12). Fixed vectors pin the formats forever."""

from __future__ import annotations

import hashlib
import json
import subprocess

import pytest

import cleanroom_common as cc


def test_canonical_json_is_order_and_whitespace_independent():
    a = json.loads('{"b": 1, "a": [1, 2], "c": "é"}')
    b = json.loads('{"c":"é","a":[1,2],"b":1}')
    assert cc.canonical_json(a) == cc.canonical_json(b) == '{"a":[1,2],"b":1,"c":"é"}'.encode()


def test_normalize_ws():
    assert cc.normalize_ws("  a\tb\n\n c  ") == "a b c"


def test_tokens_split_on_non_alphanumerics_and_non_ascii():
    assert cc.tokens("Hello, WORLD! x-1_2 caféx") == ["hello", "world", "x", "1", "2", "caf", "x"]


def test_grams_are_ordered_windows():
    assert cc.grams("a b c d e") == ["a b c d", "b c d e"]
    assert cc.grams("a b c") == []


def test_fp_digest_fixed_vector():
    # Pinned: changing the tokenizer or HMAC construction must break this test.
    d = cc.fp_digest(b"salt-salt-salt-salt-salt-salt-32", "a b c d")
    assert d.hex() == __import__("hmac").new(b"salt-salt-salt-salt-salt-salt-32", b"a b c d",
                                             hashlib.sha256).hexdigest()
    assert len(d) == 32


def test_fingerprint_excludes_requirement_grams():
    salt = b"x" * 32
    req = cc.gram_set("the system must accept a request")
    digs = cc.fingerprint_digests(salt, "the system must accept a request with key zz9", req)
    expected = {cc.fp_digest(salt, g) for g in ["accept a request with", "a request with key",
                                                "request with key zz9"]}
    assert digs == expected


def test_fp_file_roundtrip_sorted_and_deduplicated(tmp_path):
    digs = [b"\x02" * 32, b"\x01" * 32, b"\x02" * 32]
    p = tmp_path / "fp" / "m1.bin"
    assert cc.write_fp_file(p, digs) == 2
    assert p.read_bytes() == b"\x01" * 32 + b"\x02" * 32
    assert cc.read_fp_file(p) == {b"\x01" * 32, b"\x02" * 32}


def test_fp_file_rejects_bad_length(tmp_path):
    p = tmp_path / "bad.bin"
    p.write_bytes(b"\x00" * 31)
    with pytest.raises(cc.CliError):
        cc.read_fp_file(p)


def test_sealed_commit_hash_fixed_vector():
    # AM-12 test vector (acceptance A8). Recompute by hand:
    body = ("cleanroom-envelope v1\nmilestone=2\nratio=0.30\nseed=2\n"
            f"P-2-1 {hashlib.sha256(b'one').hexdigest()}\n"
            f"P-2-10 {hashlib.sha256(b'ten').hexdigest()}\n")
    expected = hashlib.sha256(body.encode()).hexdigest()
    got = cc.sealed_commit_hash(2, 0.3, 2, [("P-2-10", b"ten"), ("P-2-1", b"one")])
    assert got == expected


def test_sealed_commit_hash_rejects_duplicates_and_bad_ratio():
    with pytest.raises(cc.CliError):
        cc.sealed_commit_hash(1, 0.3, 1, [("P-1-1", b"a"), ("P-1-1", b"b")])
    with pytest.raises(cc.CliError):
        cc.sealed_commit_hash(1, 1.0, 1, [])


def test_parse_probe_header_with_comment_markers():
    text = "# id: P-1-3\n# requirement: R-2.1\n# class: idempotency\n# interpretation: none\nprint(1)\n"
    h = cc.parse_probe_header(text)
    assert h == {"id": "P-1-3", "requirement": "R-2.1", "class": "idempotency", "interpretation": "none"}


def test_parse_probe_header_requires_id():
    with pytest.raises(cc.CliError):
        cc.parse_probe_header("# requirement: R-1\n")
    with pytest.raises(cc.CliError):
        cc.parse_probe_header("# id: has space\n")


def test_read_secret_env(monkeypatch):
    monkeypatch.delenv("FP_SALT", raising=False)
    with pytest.raises(cc.CliError, match="not set"):
        cc.read_secret_env("FP_SALT")
    monkeypatch.setenv("FP_SALT", "short")
    with pytest.raises(cc.CliError, match="shorter"):
        cc.read_secret_env("FP_SALT")
    monkeypatch.setenv("FP_SALT", "a" * 40)
    assert cc.read_secret_env("FP_SALT") == b"a" * 40
    with pytest.raises(cc.CliError):
        cc.read_secret_env("lower-case")


def test_iter_probe_files_skips_hidden_and_rejects_symlinks(tmp_path):
    (tmp_path / "a.py").write_text("x")
    (tmp_path / ".opened").write_text("x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.py").write_text("x")
    assert [p.name for p in cc.iter_probe_files(tmp_path)] == ["a.py", "b.py"]
    (tmp_path / "link.py").symlink_to(tmp_path / "a.py")
    with pytest.raises(cc.CliError):
        cc.iter_probe_files(tmp_path)


def test_parser_usage_error_exits_3():
    p = cc.Parser(prog="t")
    p.add_argument("--x", required=True)
    with pytest.raises(SystemExit) as exc:
        p.parse_args([])
    assert exc.value.code == cc.EXIT_USAGE


@pytest.mark.parametrize("extra", [
    "[include]\n\tpath = /tmp/elsewhere\n",
    '[includeIf "gitdir:/"]\n\tpath = x\n',
    "[remote \"origin\"]\n\tpromisor = true\n\tpartialclonefilter = blob:none\n",
    "[extensions]\n\tpartialClone = origin\n",
])
def test_mirror_refuses_a_source_that_pulls_in_other_config_or_remotes(tmp_path, extra):
    # Review 3, B-5: the mirror never follows the source repo's include or promisor settings
    repo = tmp_path / "r"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    with open(repo / ".git" / "config", "a") as f:
        f.write(extra)
    with pytest.raises(cc.CliError):
        with cc.repo_mirror(repo):
            pass
    assert cc.git_env()["GIT_NO_LAZY_FETCH"] == "1"


def test_mirror_refuses_a_git_pointer_file(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    (repo / ".git").write_text("gitdir: /somewhere/else\n")
    with pytest.raises(cc.CliError):
        with cc.repo_mirror(repo):
            pass


def test_summary_folds_line_breaks_from_tool_output(capsys):
    # Review 3, B-8: a multi-line stderr in a failure message no longer crashes the script
    cc.summary("SETUP FAIL git clone: fatal: one\nhint: two\r\n\n")
    assert capsys.readouterr().out == "SETUP FAIL git clone: fatal: one | hint: two\n"


@pytest.mark.parametrize("blank", ["ᅟ", "ᅠ", "ㅤ", "ﾠ", "⠀"])
def test_fold_drops_blank_letters(blank):
    # Review 3, M2 residual: Hangul fillers and the braille blank cannot split a word
    assert cc.fold(f"ac{blank}cepted") == "accepted"


def test_mirror_refuses_a_linked_worktree_common_dir(tmp_path):
    # Review 4, L3: settings in a common dir are read by git but not by the check, so refuse it
    repo = tmp_path / "r"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".git" / "commondir").write_text("../../elsewhere\n")
    with pytest.raises(cc.CliError):
        with cc.repo_mirror(repo):
            pass


def test_flags_are_never_abbreviated():
    # Review 5, finding 3: `--ur` for `--url` would hide a flag from the audit
    p = cc.Parser(prog="x")
    p.add_argument("--url")
    with pytest.raises(SystemExit) as exc:
        p.parse_args(["--ur", "u"])
    assert exc.value.code == cc.EXIT_USAGE
    assert p.parse_args(["--url", "u"]).url == "u"
