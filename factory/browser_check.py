#!/usr/bin/env python3
"""browser_check.py: can the Examiner drive a headless browser with no network? (A15)

    browser_check.py [--executable /path/to/chromium] [--expect-offline]

Run it inside the Examiner sandbox on Day 0. It loads a self-contained page (a data: URL,
so no network is involved), clicks a button, and checks the page reacted at a narrow and a
wide viewport. It tries Python Playwright first, then Node Playwright.

--expect-offline also checks that an outside host is NOT reachable from here, which is
what the graded sandbox looks like. It passes only when the fetch fails.

If no engine works, it prints the fallback to record in FACTORY.md: interface probes
become plain HTTP probes of the served pages (status, markup, state transitions through
requests). They are weaker, and the write-up must say so.

Exit codes: 0 a browser works (and offline holds, if asked), 1 not available or not offline, 3 usage.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import cleanroom_common as cc

PAGE = ("data:text/html,<!doctype html><title>check</title>"
        "<button id=b onclick=\"document.getElementById('o').textContent='clicked:'+innerWidth\">go</button>"
        "<p id=o>idle</p>")

PY = """
import json, sys
from playwright.sync_api import sync_playwright
exe = sys.argv[1] or None
out = []
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
    for w in (360, 1280):
        pg = b.new_page(viewport={"width": w, "height": 800})
        pg.goto(sys.argv[2]); pg.click("#b")
        out.append(pg.text_content("#o"))
    v = b.version; b.close()
print(json.dumps({"engine": "python-playwright", "version": v, "results": out}))
"""

JS = """
const { chromium } = require('playwright');
(async () => {
  const exe = process.argv[2] || undefined;
  const b = await chromium.launch(exe ? { executablePath: exe } : {});
  const out = [];
  for (const w of [360, 1280]) {
    const pg = await b.newPage({ viewport: { width: w, height: 800 } });
    await pg.goto(process.argv[3]); await pg.click('#b');
    out.push(await pg.textContent('#o'));
  }
  const v = b.version(); await b.close();
  console.log(JSON.stringify({ engine: 'node-playwright', version: v, results: out }));
})().catch(e => { console.error(String(e).split('\\n')[0]); process.exit(1); });
"""


def attempt(cmd: list[str]) -> tuple[dict | None, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, type(exc).__name__
    if p.returncode != 0:
        return None, (p.stderr.strip().splitlines() or ["exit " + str(p.returncode)])[-1][:160]
    try:
        return json.loads(p.stdout.strip().splitlines()[-1]), ""
    except (ValueError, IndexError):
        return None, "unreadable output"


def offline() -> tuple[bool, str]:
    try:
        urllib.request.urlopen("https://example.com/", timeout=5)
        return False, "an outside host answered"
    except Exception as exc:  # noqa: BLE001 - any failure to reach out is the expected result
        return True, type(exc).__name__


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="browser_check.py", description="Headless browser check for the Examiner.")
    parser.add_argument("--executable", default="")
    parser.add_argument("--expect-offline", action="store_true")
    args = parser.parse_args(argv)

    reasons = []
    with tempfile.TemporaryDirectory() as tmp:
        py, js = Path(tmp) / "check.py", Path(tmp) / "check.js"
        py.write_text(PY)
        js.write_text(JS)
        result, why = attempt([sys.executable, "-I", str(py), args.executable, PAGE])
        if result is None:
            reasons.append(f"python: {why}")
            node = shutil.which("node")
            if node:
                result, why = attempt([node, str(js), args.executable, PAGE])
                if result is None:
                    reasons.append(f"node: {why}")
            else:
                reasons.append("node: not installed")

    ok = result is not None and result.get("results") == ["clicked:360", "clicked:1280"]
    if result is not None and not ok:
        reasons.append(f"page did not react as expected: {result.get('results')}")
    off_ok, off_how = offline() if args.expect_offline else (True, "")
    if ok and off_ok:
        cc.summary(f"BROWSER PASS engine={result['engine']} version={result['version']} viewports=360,1280"
                   + (f" offline=yes ({off_how})" if args.expect_offline else ""))
        return cc.EXIT_OK
    if ok:
        cc.summary(f"BROWSER FAIL engine={result['engine']} offline=NO ({off_how})")
        return cc.EXIT_FAIL
    cc.summary("BROWSER UNAVAILABLE " + "; ".join(reasons))
    print("fallback: interface probes become plain HTTP probes of the served pages; "
          "record this in FACTORY.md as a known limitation (A15)")
    return cc.EXIT_FAIL


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
