from common import *


def _invalid_keywords(keyword):
    return (keyword[:-1] + 'X', keyword[:-1], keyword + 'X', '',
            keyword + '\x00suffix', keyword[:1])


def test_insert_rejects_invalid_keywords():
    env = Env(decodeResponses=False)
    for command in ('BF.INSERT', 'CF.INSERT', 'CF.INSERTNX'):
        options = [('ITEMS', ['new']), ('CAPACITY', [100, 'ITEMS', 'new']),
                   ('NOCREATE', ['ITEMS', 'new'])]
        if command == 'BF.INSERT':
            options += [('ERROR', [0.01, 'ITEMS', 'new']),
                        ('EXPANSION', [2, 'ITEMS', 'new']),
                        ('NONSCALING', ['ITEMS', 'new'])]
        for existing in (False, True):
            env.cmd('DEL', 'filter')
            if existing:
                env.cmd(command, 'filter', 'ITEMS', 'original')
            before = (env.cmd('EXISTS', 'filter'), env.cmd('DUMP', 'filter'))
            for keyword, tail in options:
                for invalid in _invalid_keywords(keyword):
                    env.expect(command, 'filter', invalid, *tail).error().contains(
                        'Unknown argument received')
                    env.assertEqual(
                        (env.cmd('EXISTS', 'filter'), env.cmd('DUMP', 'filter')), before)
            # The transposition from MOD-8175 must also be rejected.
            env.expect(command, 'filter', 'ITMES', 'new').error().contains(
                'Unknown argument received')
            env.assertEqual(
                (env.cmd('EXISTS', 'filter'), env.cmd('DUMP', 'filter')), before)


def test_insert_accepts_complete_keywords():
    env = Env(decodeResponses=False)
    for command in ('BF.INSERT', 'CF.INSERT', 'CF.INSERTNX'):
        for transform in (str.upper, str.lower, str.title):
            env.cmd('DEL', 'filter')
            options = [transform('CAPACITY'), 100]
            if command == 'BF.INSERT':
                options += [transform('ERROR'), 0.01, transform('EXPANSION'), 2,
                            transform('NONSCALING')]
            env.assertEqual(env.cmd(command, 'filter', *options,
                                    transform('ITEMS'), 'original'), [1])
            env.assertEqual(env.cmd(command, 'filter', transform('NOCREATE'),
                                    transform('ITEMS'), 'new'), [1])
            env.cmd('DEL', 'filter')
            env.expect(command, 'filter', transform('NOCREATE'),
                       transform('ITEMS'), 'new').error()
            env.assertEqual(env.cmd('EXISTS', 'filter'), 0)


def test_topk_requires_complete_withcount():
    env = Env(decodeResponses=False)
    env.cmd('TOPK.RESERVE', 'topk', 3)
    env.cmd('TOPK.ADD', 'topk', 'foo')
    before = env.cmd('DUMP', 'topk')
    for invalid in _invalid_keywords('WITHCOUNT'):
        env.expect('TOPK.LIST', 'topk', invalid).error().contains(
            'WITHCOUNT keyword expected')
        env.assertEqual(env.cmd('DUMP', 'topk'), before)
    for keyword in ('WITHCOUNT', 'withcount', 'WithCount'):
        env.assertEqual(env.cmd('TOPK.LIST', 'topk', keyword), [b'foo', 1])
    env.assertEqual(env.cmd('TOPK.LIST', 'topk'), [b'foo'])
