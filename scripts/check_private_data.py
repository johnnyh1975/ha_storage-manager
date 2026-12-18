#!/usr/bin/env python3
"""Refuse private data in the lines a change adds.

Looks for e-mail addresses, IP addresses outside documentation/loopback
ranges, tokens and personal home folders. With --base HEAD (or no git
history) the whole tree is scanned.
"""

from __future__ import annotations

import argparse
import ipaddress
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip"}
SKIP_PATHS = ("frontend/package-lock.json", "custom_components/storage_manager/frontend/")

PATTERNS = {
    "e-mail address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "JWT / access token": re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "GitHub token": re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    "bearer token": re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
    "personal home folder": re.compile(
        r"(/Users/|/home/|C:\\Users\\)(?!runner|user|USER|<|\{|\$)[A-Za-z0-9._-]+"
    ),
}
# database URLs of the CI service containers (user@127.0.0.1) are not addresses
ALLOWED_EMAILS = re.compile(
    r"(noreply|example\.(com|org)|users\.noreply\.github\.com|@127\.0\.0\.1\b)"
)
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
ALLOWED_NETS = [
    ipaddress.ip_network(n)
    for n in ("127.0.0.0/8", "0.0.0.0/8", "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")
]


def added_lines(base: str) -> list[tuple[str, str]]:
    if base == "HEAD":
        out = []
        for path in subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines():
            if path.endswith(tuple(SKIP_SUFFIXES)) or path.startswith(SKIP_PATHS):
                continue
            try:
                for line in (ROOT / path).read_text(encoding="utf-8").splitlines():
                    out.append((path, line))
            # two clauses: the file also runs under Python before 3.14
            except UnicodeDecodeError:
                continue
            except FileNotFoundError:
                continue
        return out
    diff = subprocess.check_output(["git", "diff", "--unified=0", base, "--"], cwd=ROOT, text=True)
    out = []
    current = ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            if current.endswith(tuple(SKIP_SUFFIXES)) or current.startswith(SKIP_PATHS):
                continue
            out.append((current, line[1:]))
    return out


def check(lines: list[tuple[str, str]]) -> list[str]:
    findings = []
    for path, line in lines:
        if path == "scripts/check_private_data.py":
            continue
        for label, pattern in PATTERNS.items():
            for match in pattern.finditer(line):
                if label == "e-mail address" and ALLOWED_EMAILS.search(match.group(0)):
                    continue
                findings.append(f"{path}: {label}: {match.group(0)}")
        for match in IPV4.finditer(line):
            # a pinned version such as actionlint-py==1.7.12.25 is no address
            if re.search(r"(?:==|>=|<=|~=|!=)\s*$", line[: match.start()]):
                continue
            try:
                ip = ipaddress.ip_address(match.group(0))
            except ValueError:
                continue
            if not any(ip in net for net in ALLOWED_NETS):
                findings.append(f"{path}: IP address: {ip}")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--base", default="HEAD", help="git ref to diff against; HEAD scans the whole tree"
    )
    args = parser.parse_args()
    try:
        lines = added_lines(args.base)
    except subprocess.CalledProcessError:
        lines = added_lines("HEAD")
    findings = check(lines)
    if findings:
        print("Possible private data found:")
        print("\n".join(findings))
        return 1
    print(f"OK: no private data in {len(lines)} checked lines.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
