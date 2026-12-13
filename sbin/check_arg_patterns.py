#!/usr/bin/env python3
"""Fail on argument-handling patterns that caused repeat bugs (MOD-21794).

Each pattern below has shipped at least one bug in RedisTimeSeries or RedisBloom:

  arg-index      RMUtil_ArgIndex/RMUtil_ArgExists search the whole argument list, so a label
                 name or value equal to a keyword is taken as that keyword.
  first-letter   Dispatch on the first character of an argument (tolower(*arg)), so any word
                 with that first letter is accepted as the keyword.
  strcmp         strcmp/strcasecmp/strncasecmp/strncmp on an argument stops at the first NUL,
                 and the n-variants accept prefixes when n is the argument length.
  reply-cstring  RedisModule_ReplyWithCString with a non-literal truncates user data at NUL.
  format-s       "%s" formatting of user data truncates it at NUL.

Every current use is listed in sbin/arg_patterns_allowlist.txt with a reason. The check
fails when a new use appears, and when an allowlisted use is gone (delete its entry).
Run with --list to print the current uses in allowlist format.

Comments are ignored, string literals are kept. Matching is per line, except for
reply-cstring, which also matches a call split across lines; its entry joins those lines.
"""
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ALLOWLIST = ROOT / "sbin" / "arg_patterns_allowlist.txt"
SOURCES = ("src/**/*.c", "src/**/*.h")
EXCLUDE = ("src/fast_double_parser_c/",)  # vendored code

PATTERNS = {
    "arg-index": re.compile(r"\bRMUtil_Arg(Index|Exists)\s*\("),
    # tolower(*arg), tolower(arg[0]), tolower(argv[i][0]), optionally cast to (unsigned) char.
    "first-letter": re.compile(
        r"\bto(lower|upper)\s*\(\s*(\(\s*(unsigned\s+)?char\s*\)\s*)?(\*|[\w.>-]+\s*(\[[^\]]*\]\s*)*\[\s*0\s*\])"
    ),
    "strcmp": re.compile(r"\b(strcmp|strcasecmp|strncasecmp|strncmp)\s*\("),
    "reply-cstring": re.compile(r"\bRedisModule_ReplyWithCString\s*\([^,]*,\s*[^\"\s]"),  # may span lines
    "format-s": re.compile(r"%s"),
}


# String and char literals are matched so that comment markers inside them are kept.
TOKENS = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|//[^\n]*|/\*.*?\*/', re.S)


def blank_comments(text):
    """Replace comments with spaces, keeping newlines so line numbers stay the same."""
    def blank(m):
        tok = m.group()
        return tok if tok[0] in "\"'" else re.sub(r"[^\n]", " ", tok)
    return TOKENS.sub(blank, text)


def normalize(line):
    return " ".join(line.split())


def scan():
    hits = []  # (pattern, path, code, lineno)
    files = sorted({p for glob in SOURCES for p in ROOT.glob(glob)})
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(EXCLUDE):
            continue
        text = path.read_text(errors="replace")
        hits += find(rel, text)
    return hits


def find(rel, text):
    hits = []
    lines, code = text.split("\n"), blank_comments(text)
    for lineno, line in enumerate(code.split("\n"), 1):
        for name, regex in PATTERNS.items():
            if name != "reply-cstring" and regex.search(line):
                hits.append((name, rel, normalize(lines[lineno - 1]), lineno))
    for m in PATTERNS["reply-cstring"].finditer(code):
        first, last = code.count("\n", 0, m.start()), code.count("\n", 0, m.end() - 1)
        hits.append(("reply-cstring", rel, normalize(" ".join(lines[first:last + 1])), first + 1))
    return hits


def load_allowlist():
    entries = collections.Counter()
    for raw in ALLOWLIST.read_text().splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = [p.strip() for p in raw.split(" | ", 2)]
        if len(parts) != 3 or parts[0] not in PATTERNS:
            sys.exit(f"{ALLOWLIST.name}: malformed entry: {raw}")
        entries[tuple(parts)] += 1
    return entries


def entry(pattern, path, code):
    return f"{pattern} | {path} | {code}"


def selftest():
    src = 'a(); // strcmp(x)\n/* strcmp(\n * y) */ *p = strcmp(a, b);\nf("// %s", s); c = \'"\';\n'
    out = blank_comments(src)
    assert out.count("\n") == src.count("\n")
    assert "strcmp(x)" not in out and "strcmp(\n" not in out
    assert "*p = strcmp(a, b);" in out and '"// %s"' in out
    split = find("t.c", 'RedisModule_ReplyWithCString(\n    ctx, name);\nRedisModule_ReplyWithCString(ctx, "ok");\n')
    assert split == [("reply-cstring", "t.c", "RedisModule_ReplyWithCString( ctx, name);", 1)], split
    first = PATTERNS["first-letter"]
    for use in ("tolower(*arg)", "tolower(arg[0])", "tolower((unsigned char)*arg)", "toupper(argv[i][0])",
                "tolower( (char) p->s[0])"):
        assert first.search(use), use
    for other in ("tolower(s[i])", "tolower(cmd[len - 1])"):
        assert not first.search(other), other


def main():
    selftest()
    hits = scan()
    if "--list" in sys.argv[1:]:
        for pattern, path, code, _ in hits:
            print(entry(pattern, path, code))
        return 0

    budget = load_allowlist()
    failed = 0
    for pattern, path, code, lineno in hits:
        key = (pattern, path, code)
        if budget[key] > 0:
            budget[key] -= 1
        else:
            failed += 1
            print(f"{path}:{lineno}: new {pattern} use: {code}")
    for key in (+budget).elements():
        failed += 1
        print(f"{ALLOWLIST.name}: stale entry, delete it: {entry(*key)}")

    if failed:
        print(
            f"\n{failed} problem(s). Parse arguments as whole, length-aware tokens in option "
            f"positions only, and reply with RedisModule_ReplyWithStringBuffer or the original "
            f"RedisModuleString. If a new use is justified, add its line to "
            f"sbin/{ALLOWLIST.name} under a reason. See {pathlib.Path(__file__).name} for the "
            f"patterns."
        )
        return 1
    print(f"OK: {len(hits)} allowlisted uses, no new ones.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
