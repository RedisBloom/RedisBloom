"""Argument-handling tests generated from commands.json (MOD-21794).

The per-ticket regression tests pin single cases. These cover three bug classes for every
command and keyword that commands.json documents:

* Keyword variants. A misspelled, truncated, extended, empty or NUL-suffixed keyword, and a
  NUL-suffixed number, must return an error and leave the keyspace unchanged.
* Dropped tokens. Leaving out one token, other than an optional flag or one item of a list,
  must return an error and leave the keyspace unchanged, so a keyword without its value is
  rejected. INVALID adds option conflicts and out-of-range numbers, which commands.json
  cannot describe.
* Binary data. Items with NUL and non-UTF-8 bytes must come back byte-for-byte in every
  reply, and must not match an item that only shares their prefix up to the NUL.

EXAMPLES holds valid commands. test_examples_cover_commands_json fails when a command or a
keyword in commands.json has no example, so a newly documented argument is covered as soon
as it gets one.

KNOWN_FAILURES lists the failures whose bug is still open. Every failure must match a rule,
and every rule must match a failure, so a fix must also delete its rule.
"""
from common import *
import json
import re
import redis

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'commands.json')) as f:
    COMMANDS = json.load(f)


def _walk(args):
    for arg in args:
        yield arg
        yield from _walk(arg.get('arguments', []))


def _keywords(cmd):
    return {a['token'].upper() for a in _walk(COMMANDS[cmd].get('arguments', [])) if 'token' in a}


def _flags(cmd):
    # Keywords that can be left out on their own: optional flags, and the choices of an optional
    # oneof that has no keyword of its own (BF.INFO CAPACITY | SIZE | ...).
    out = set()

    def visit(args, in_optional_oneof):
        for arg in args:
            if arg['type'] == 'pure-token' and (arg.get('optional') or in_optional_oneof):
                out.add(arg['token'].upper())
            bare = arg['type'] == 'oneof' and arg.get('optional', False) and 'token' not in arg
            visit(arg.get('arguments', []), bare)
    visit(COMMANDS[cmd].get('arguments', []), False)
    return out


KEYWORDS = set().union(*map(_keywords, COMMANDS))
ITEM_COMMANDS = sorted(c for c, d in COMMANDS.items()
                       if any(a['name'] in ('item', 'items') and a['type'] == 'string' for a in _walk(d['arguments'])))

# All keys share one hash tag, so multi-key commands work on a cluster.
B, C, M, M2, T, G, G2, N = ('{a}' + k for k in ('bf', 'cf', 'cms', 'cms2', 'topk', 'td', 'td2', 'n'))
SETUP = [
    ['BF.RESERVE', B, 0.01, 100], ['BF.ADD', B, 'a'],
    ['CF.RESERVE', C, 100], ['CF.ADD', C, 'a'],
    ['CMS.INITBYDIM', M, 100, 5], ['CMS.INCRBY', M, 'a', 1], ['CMS.INITBYDIM', M2, 100, 5],
    ['TOPK.RESERVE', T, 3], ['TOPK.ADD', T, 'a'],
    ['TDIGEST.CREATE', G], ['TDIGEST.ADD', G, 1, 2, 3], ['TDIGEST.CREATE', G2], ['TDIGEST.ADD', G2, 4],
]
DUMP = object()  # replaced by the iterator and data of the first SCANDUMP chunk of the setup filter

# (setup, command) pairs. Strings that are keywords get keyword variants, ints and floats get
# NUL variants, everything else (keys, items) is left alone.
EXAMPLES = [
    (SETUP, ['BF.RESERVE', N, 0.01, 100, 'EXPANSION', 2]),
    (SETUP, ['BF.RESERVE', N, 0.01, 100, 'NONSCALING']),
    (SETUP, ['BF.ADD', B, 'b']),
    (SETUP, ['BF.MADD', B, 'b', 'c']),
    (SETUP, ['BF.INSERT', N, 'CAPACITY', 100, 'ERROR', 0.01, 'EXPANSION', 2, 'ITEMS', 'b']),
    (SETUP, ['BF.INSERT', N, 'CAPACITY', 100, 'ERROR', 0.01, 'NONSCALING', 'ITEMS', 'b']),
    (SETUP, ['BF.INSERT', B, 'NOCREATE', 'ITEMS', 'b']),
    (SETUP, ['BF.EXISTS', B, 'a']),
    (SETUP, ['BF.MEXISTS', B, 'a', 'b']),
    (SETUP, ['BF.SCANDUMP', B, 0]),
    (SETUP, ['BF.LOADCHUNK', N, DUMP]),
    (SETUP, ['BF.INFO', B]),
    *((SETUP, ['BF.INFO', B, opt]) for opt in ('CAPACITY', 'SIZE', 'FILTERS', 'ITEMS', 'EXPANSION')),
    (SETUP, ['BF.CARD', B]),
    (SETUP, ['CF.RESERVE', N, 100, 'BUCKETSIZE', 2, 'MAXITERATIONS', 20, 'EXPANSION', 1]),
    (SETUP, ['CF.ADD', C, 'b']),
    (SETUP, ['CF.ADDNX', C, 'b']),
    (SETUP, ['CF.INSERT', N, 'CAPACITY', 100, 'ITEMS', 'b']),
    (SETUP, ['CF.INSERT', C, 'NOCREATE', 'ITEMS', 'b']),
    (SETUP, ['CF.INSERTNX', N, 'CAPACITY', 100, 'ITEMS', 'b']),
    (SETUP, ['CF.INSERTNX', C, 'NOCREATE', 'ITEMS', 'b']),
    (SETUP, ['CF.EXISTS', C, 'a']),
    (SETUP, ['CF.MEXISTS', C, 'a', 'b']),
    (SETUP, ['CF.DEL', C, 'a']),
    (SETUP, ['CF.COUNT', C, 'a']),
    (SETUP, ['CF.SCANDUMP', C, 0]),
    (SETUP, ['CF.LOADCHUNK', N, DUMP]),
    (SETUP, ['CF.INFO', C]),
    (SETUP, ['CMS.INITBYDIM', N, 100, 5, 'CELL_SIZE', 4]),
    (SETUP, ['CMS.INITBYPROB', N, 0.01, 0.01, 'CELL_SIZE', 4]),
    (SETUP, ['CMS.INCRBY', M, 'a', 1, 'b', 2]),
    (SETUP, ['CMS.QUERY', M, 'a', 'b']),
    (SETUP, ['CMS.MERGE', M2, 1, M, 'WEIGHTS', 2]),
    (SETUP, ['CMS.INFO', M]),
    (SETUP, ['TOPK.RESERVE', N, 3, 50, 5, 0.9]),
    (SETUP, ['TOPK.ADD', T, 'b', 'c']),
    (SETUP, ['TOPK.INCRBY', T, 'a', 1, 'b', 2]),
    (SETUP, ['TOPK.QUERY', T, 'a', 'b']),
    (SETUP, ['TOPK.COUNT', T, 'a', 'b']),
    (SETUP, ['TOPK.LIST', T, 'WITHCOUNT']),
    (SETUP, ['TOPK.INFO', T]),
    (SETUP, ['TDIGEST.CREATE', N, 'COMPRESSION', 100]),
    (SETUP, ['TDIGEST.RESET', G]),
    (SETUP, ['TDIGEST.ADD', G, 1.5, 2]),
    (SETUP, ['TDIGEST.MERGE', N, 2, G, G2, 'COMPRESSION', 100, 'OVERRIDE']),
    (SETUP, ['TDIGEST.MIN', G]),
    (SETUP, ['TDIGEST.MAX', G]),
    (SETUP, ['TDIGEST.QUANTILE', G, 0.5, 0.9]),
    (SETUP, ['TDIGEST.CDF', G, 1.5, 2]),
    (SETUP, ['TDIGEST.TRIMMED_MEAN', G, 0.1, 0.9]),
    (SETUP, ['TDIGEST.RANK', G, 1.5, 2]),
    (SETUP, ['TDIGEST.REVRANK', G, 1.5, 2]),
    (SETUP, ['TDIGEST.BYRANK', G, 0, 1]),
    (SETUP, ['TDIGEST.BYREVRANK', G, 0, 1]),
    (SETUP, ['TDIGEST.INFO', G]),
]

# (setup, command) pairs that must return an error and leave the keyspace unchanged: option
# conflicts and out-of-range numbers.
INVALID = [
    *((SETUP, ['BF.INSERT', B, 'NOCREATE', *opt, 'ITEMS', 'b']) for opt in (['CAPACITY', 100], ['ERROR', 0.01])),
    (SETUP, ['CF.INSERT', C, 'NOCREATE', 'CAPACITY', 100, 'ITEMS', 'b']),
    (SETUP, ['BF.RESERVE', N, 0.01, 100, 'NONSCALING', 'EXPANSION', 2]),
    *((SETUP, ['BF.RESERVE', N, *opt]) for opt in ([0, 100], [1, 100], [-0.1, 100], [0.01, 0])),
    (SETUP, ['BF.SCANDUMP', B, -1]),
    *((SETUP, ['CF.RESERVE', N, *opt]) for opt in ([0], [100, 'BUCKETSIZE', 0], [100, 'MAXITERATIONS', 0])),
    *((SETUP, ['CMS.INITBYDIM', N, *opt]) for opt in ([0, 5], [100, 0])),
    *((SETUP, ['CMS.INITBYPROB', N, *opt]) for opt in ([0, 0.01], [1, 0.01], [0.01, 0], [0.01, 1])),
    (SETUP, ['CMS.MERGE', M2, 0, M]),
    *((SETUP, ['TOPK.RESERVE', N, *opt]) for opt in ([0], [3, 50, 5, 1.5])),
    (SETUP, ['TDIGEST.CREATE', N, 'COMPRESSION', 0]),
    (SETUP, ['TDIGEST.MERGE', N, 0, G]),
    (SETUP, ['TDIGEST.QUANTILE', G, 1.5]),
    (SETUP, ['TDIGEST.BYRANK', G, -1]),
    (SETUP, ['TDIGEST.TRIMMED_MEAN', G, 0.9, 0.1]),
]

# Binary items: NUL plus a non-UTF-8 byte. I2 shares I1's prefix up to the NUL, and I0 is
# that prefix, so code that handles items as C strings sees all three as equal.
I1, I2, I0 = b'i\x00\xff1', b'i\x00\xff2', b'i'
NAMES = {I1: 'I1', I2: 'I2', I0: 'I0', N: 'key'}
# Per type: how to create the key, the commands that write I1, and the reads that must then
# see I1 exactly. Every command with an item argument must appear in one of them.
BINARY = {
    'bf': ([['BF.RESERVE', N, 0.0001, 100]],
           [['BF.ADD', N, I1], ['BF.MADD', N, I1], ['BF.INSERT', N, 'ITEMS', I1]],
           [(['BF.EXISTS', N, I1], 1), (['BF.EXISTS', N, I2], 0), (['BF.MEXISTS', N, I1, I2, I0], [1, 0, 0])]),
    'cf': ([['CF.RESERVE', N, 100]],
           [['CF.ADD', N, I1], ['CF.ADDNX', N, I1], ['CF.INSERT', N, 'ITEMS', I1], ['CF.INSERTNX', N, 'ITEMS', I1]],
           [(['CF.EXISTS', N, I1], 1), (['CF.EXISTS', N, I2], 0), (['CF.MEXISTS', N, I1, I2, I0], [1, 0, 0]),
            (['CF.COUNT', N, I2], 0), (['CF.COUNT', N, I1], 1), (['CF.DEL', N, I2], 0), (['CF.DEL', N, I1], 1)]),
    'cms': ([['CMS.INITBYDIM', N, 2000, 5]],
            [['CMS.INCRBY', N, I1, 5]],
            [(['CMS.QUERY', N, I1, I2, I0], [5, 0, 0])]),
    # k=1, and an item that reaches the count of the listed one expels it. The expelled-item
    # reply of TOPK.ADD and TOPK.INCRBY must carry it intact.
    'topk': ([['TOPK.RESERVE', N, 1, 50, 5, 0.9]],
             [['TOPK.ADD', N, I1], ['TOPK.INCRBY', N, I1, 1]],
             [(['TOPK.LIST', N], [I1]), (['TOPK.LIST', N, 'WITHCOUNT'], [I1, 1]),
              (['TOPK.QUERY', N, I1, I2, I0], [1, 0, 0]), (['TOPK.COUNT', N, I1, I2, I0], [1, 0, 0]),
              (['TOPK.ADD', N, I2], [I1]), (['TOPK.LIST', N], [I2]),
              (['TOPK.INCRBY', N, I1, 10], [I2]), (['TOPK.LIST', N], [I1])]),
}

# (regex over the failure id, reason). Every failure must match a rule, and every rule must
# match a failure: a rule that matches nothing is fixed and must be deleted. The rules name
# commands and keywords explicitly, so a new command or keyword with the same bug still fails.
KNOWN_FAILURES = [
    (r"variant: BF\.INSERT (CAPACITY|ERROR|EXPANSION|ITEMS|NOCREATE|NONSCALING) -> .* accepted wrote$",
     'MOD-8175: keyword matched by its first letters'),
    (r"variant: CF\.INSERT(NX)? (CAPACITY|ITEMS|NOCREATE) -> .* accepted wrote$",
     'MOD-21753: keyword matched by its first letter'),
    (r"variant: TOPK\.LIST WITHCOUNT -> ('WITHCOUN'|''|'WITHCOUNT\\x00x') accepted$",
     'MOD-8175: WITHCOUNT matched as a prefix'),
    (r"binary: TOPK\.(ADD key I1|INCRBY key I1 1) then TOPK\.(LIST key( WITHCOUNT)?|ADD key I2|INCRBY key I1 10)"
     r" -> \[b'i'", 'MOD-21755: TopK replies truncate items at NUL'),
    (r"variant: (BF\.RESERVE (EXPANSION|NONSCALING)|CF\.RESERVE (BUCKETSIZE|EXPANSION|MAXITERATIONS)"
     r"|TDIGEST\.MERGE (COMPRESSION|OVERRIDE)) -> .* accepted wrote$",
     'MOD-21794 (no ticket yet): misspelled optional keywords are ignored'),
    (r"variant: CMS\.INITBY(DIM|PROB) CELL_SIZE -> 'CELL_SIZE\\x00x' accepted wrote$",
     'MOD-21794 (no ticket yet): CELL_SIZE compared up to the NUL'),
    (r"variant: TOPK\.INCRBY 2 -> '2\\x00x' wrote$",
     'MOD-21794 (no ticket yet): items before a bad increment are applied'),
    (r"drop: (BF\.RESERVE EXPANSION after 100|TDIGEST\.MERGE COMPRESSION after \{a\}td2) accepted wrote$",
     'MOD-21794 (no ticket yet): a value without its keyword is ignored'),
    (r"invalid: BF\.INSERT \{a\}bf NOCREATE (CAPACITY 100|ERROR 0\.01) ITEMS b accepted wrote$",
     'MOD-21751: NOCREATE with CAPACITY or ERROR is accepted'),
    (r"invalid: CF\.INSERT \{a\}cf NOCREATE CAPACITY 100 ITEMS b accepted wrote$",
     'MOD-21794 (no ticket yet): CF.INSERT accepts NOCREATE with CAPACITY, documented as mutually exclusive'),
    (r"invalid: BF\.SCANDUMP \{a\}bf -1 accepted$", 'MOD-21754: a negative cursor ends the dump'),
]


def _variants(token):
    if isinstance(token, (int, float)):
        return [f'{token}\x00x']
    if isinstance(token, str) and token.upper() in KEYWORDS:
        last = 'Y' if token[-1] in 'Xx' else 'X'
        out = [token[:-1] + last, token[:-1], token + 'X', '', token + '\x00x']
        return [v for i, v in enumerate(out) if v != token and v not in out[:i]]
    return []


def _is_key(token):
    return isinstance(token, str) and token.startswith('{a}')


def _keys(cmds):
    return sorted({t for c in cmds for t in c if _is_key(t)})


def _show(token):
    return '<chunk>' if isinstance(token, bytes) else str(token)


# Commands where every token after the key is one item of a list, so a drop leaves a valid command.
VALID_DROPS = re.compile(r'(BF\.MADD|BF\.MEXISTS|CF\.MEXISTS|CMS\.QUERY|TOPK\.(ADD|QUERY|COUNT)'
                         r'|TDIGEST\.(ADD|QUANTILE|CDF|RANK|REVRANK|BYRANK|BYREVRANK)) ')


def _drops(argv):
    # Each token after the last key, other than an optional flag, left out in turn. Tokens up
    # to the last key stay, so every command still names only {a} keys and runs the same way
    # on a cluster.
    flags = _flags(argv[0])
    first = max([i for i, t in enumerate(argv) if _is_key(t)], default=0) + 1
    for pos in range(first, len(argv)):
        what = f'{_show(argv[pos])} after {_show(argv[pos - 1])}'
        flag = isinstance(argv[pos], str) and argv[pos].upper() in flags
        if not flag and not VALID_DROPS.match(f'{argv[0]} {what}'):
            yield what, argv[:pos] + argv[pos + 1:]


def _outcome(err, changed):
    return (' accepted' if not err else '') + (' wrote' if changed else '')


class testGeneratedArgs:
    def __init__(self):
        self.env = Env(decodeResponses=False)
        conn = self.env.getClusterConnectionIfNeeded()
        # Everything goes to the shard that owns {a}.
        if isinstance(conn, redis.RedisCluster):
            conn = conn.get_redis_connection(conn.get_node_from_key('{a}'))
        self.conn = conn

    def _run(self, argv):
        try:
            reply = self.conn.execute_command(*argv)
        except redis.ResponseError as e:
            return True, e
        # Multi-item commands report a bad item as an error inside the array.
        return isinstance(reply, list) and any(isinstance(r, redis.ResponseError) for r in reply), reply

    def _reset(self, setup):
        self.env.flush()
        for cmd in setup:
            self.conn.execute_command(*cmd)

    def _snapshot(self, keys):
        # TopK keys are compared by content, the other types by DUMP.
        def one(k):
            if self.conn.execute_command('TYPE', k) == b'TopK-TYPE':
                return self.conn.execute_command('TOPK.INFO', k), self.conn.execute_command('TOPK.LIST', k, 'WITHCOUNT')
            return self.conn.execute_command('DUMP', k)
        return [one(k) for k in keys]

    def _resolve(self, argv):
        # BF.LOADCHUNK and CF.LOADCHUNK need a real chunk, taken from the setup filter of their type.
        if DUMP not in argv:
            return argv
        src = B if argv[0].startswith('BF.') else C
        it, data = self.conn.execute_command(argv[0].split('.')[0] + '.SCANDUMP', src, 0)
        pos = argv.index(DUMP)
        return argv[:pos] + [it, data] + argv[pos + 1:]

    def _check(self, failures, prefix):
        rules = [(re.compile(p), why) for p, why in KNOWN_FAILURES if p.startswith(prefix)]
        new = sorted(f for f in failures if not any(r.match(f) for r, _ in rules))
        fixed = sorted(f'{why}: {r.pattern}' for r, why in rules if not any(r.match(f) for f in failures))
        self.env.assertEqual(new, [], message='new failures: fix the bug, or add a KNOWN_FAILURES rule with its ticket')
        self.env.assertEqual(fixed, [], message='KNOWN_FAILURES rules that match nothing: delete them')

    def test_examples_cover_commands_json(self):
        for _, argv in EXAMPLES:
            self.env.assertContains(argv[0], COMMANDS)
        missing = []
        for cmd in COMMANDS:
            used = {str(t).upper() for _, argv in EXAMPLES if argv[0] == cmd for t in argv}
            missing += [f'{cmd} {kw}' for kw in sorted(_keywords(cmd) - used)] if used else [cmd]
        self.env.assertEqual(missing, [], message='commands.json entries without an example in EXAMPLES')
        covered = {c[0] for _, writers, reads in BINARY.values() for c in writers + [r for r, _ in reads]}
        self.env.assertEqual(sorted(set(ITEM_COMMANDS) - covered), [], message='item commands missing from BINARY')

    def _mutations(self, prefix, mutate):
        # Run every mutation of every example. Each must return an error and leave the keyspace unchanged.
        failures = set()
        for setup, example in EXAMPLES:
            self._reset(setup)
            argv = self._resolve(example)
            err, reply = self._run(argv)
            if err and 'unknown command' in str(reply).lower():
                continue  # not in this server build
            self.env.assertFalse(err, message=f'example failed: {argv}: {reply}')
            keys = _keys(setup + [argv])
            self._reset(setup)
            before = self._snapshot(keys)
            for what, bad in mutate(argv):
                err, reply = self._run(bad)
                changed = self._snapshot(keys) != before
                if not err or changed:
                    failures.add(f'{prefix} {argv[0]} {what}' + _outcome(err, changed))
                if changed:
                    self._reset(setup)
        self._check(failures, prefix)

    def test_keyword_variants(self):
        self._mutations('variant:', lambda argv: ((f'{token} -> {bad!r}', argv[:pos] + [bad] + argv[pos + 1:])
                                                  for pos, token in enumerate(argv[1:], 1) for bad in _variants(token)))

    def test_dropped_tokens(self):
        self._mutations('drop:', _drops)

    def test_invalid_commands(self):
        failures = set()
        for setup, argv in INVALID:
            keys = _keys(setup + [argv])
            self._reset(setup)
            before = self._snapshot(keys)
            err, reply = self._run(argv)
            changed = self._snapshot(keys) != before
            if not err or changed:
                failures.add(f'invalid: {" ".join(map(str, argv))}' + _outcome(err, changed))
        self._check(failures, 'invalid:')

    def test_binary_data(self):
        failures = set()
        name = lambda argv: ' '.join(NAMES.get(t, str(t)) for t in argv)
        for setup, writers, reads in BINARY.values():
            for writer in writers:
                self._reset(setup)
                err, reply = self._run(writer)
                if err:
                    failures.add(f'binary: {name(writer)} rejected: {reply}')
                    continue
                for argv, expected in reads:
                    err, reply = self._run(argv)
                    if reply != expected:
                        failures.add(f'binary: {name(writer)} then {name(argv)} -> {reply!r}')
        self._check(failures, 'binary:')
