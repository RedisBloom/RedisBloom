import time

from common import *
from redis import Redis


def test_nx_at_expansion_limit():
    env = Env(decodeResponses=True, useAof=True, freshEnv=True)
    if env.isCluster():
        env.skip()
    conn = env.getConnection()
    conn.execute_command('CF.RESERVE', 'cf', 16, 'BUCKETSIZE', 1, 'EXPANSION', 1)
    seeds = ['seed', '', b'\x00\xff']
    for seed in seeds:
        conn.execute_command('CF.ADD', 'cf', seed)
    for i in range(10000):
        info = conn.execute_command('CF.INFO', 'cf')
        if dict(zip(info[::2], info[1::2]))['Number of filters'] == 32:
            break
        conn.execute_command('CF.ADD', 'cf', 'item%d' % i)
    else:
        env.assertTrue(False, message='Did not reach 32 subfilters')
    absent = next('absent%d' % i for i in range(10000)
                  if not conn.execute_command('CF.EXISTS', 'cf', 'absent%d' % i))
    before = conn.execute_command('CF.INFO', 'cf')
    counts = [conn.execute_command('CF.COUNT', 'cf', seed) for seed in seeds]
    kwargs = conn.connection_pool.connection_kwargs
    for protocol in (2, 3):
        client = Redis(host=kwargs['host'], port=kwargs['port'], protocol=protocol,
                       decode_responses=False)
        try:
            for seed in seeds:
                result = client.execute_command('CF.ADDNX', 'cf', seed)
                env.assertEqual(result, 0)
                env.assertEqual(type(result), bool if protocol == 3 else int)
            for options in ([], ['NOCREATE']):
                env.assertEqual(client.execute_command('CF.INSERTNX', 'cf', *options,
                                                       'ITEMS', *seeds), [0, 0, 0])
                result = client.execute_command('CF.INSERTNX', 'cf', *options,
                                                'ITEMS', absent, 'seed', absent, 'seed')
                env.assertEqual(result[1::2], [0, 0])
                for error in result[::2]:
                    env.assertTrue(isinstance(error, ResponseError))
                    env.assertEqual(str(error), 'Maximum expansions reached')
                result = client.execute_command('CF.INSERT', 'cf', *options,
                                                'ITEMS', 'seed', absent)
                env.assertEqual(len(result), 2)
                for error in result:
                    env.assertTrue(isinstance(error, ResponseError))
                    env.assertEqual(str(error), 'Maximum expansions reached')
            for command, item in [('CF.ADD', 'seed'), ('CF.ADD', absent), ('CF.ADDNX', absent)]:
                with env.assertResponseError(contained='Maximum expansions reached'):
                    client.execute_command(command, 'cf', item)
            env.assertTrue(client.ping())  # All batch replies must be fully framed.
        finally:
            client.close()
    env.assertEqual([conn.execute_command('CF.COUNT', 'cf', seed) for seed in seeds], counts)
    env.assertEqual(conn.execute_command('CF.EXISTS', 'cf', absent), 0)
    env.assertEqual(conn.execute_command('CF.INFO', 'cf'), before)
    env.restartAndReload()
    conn = env.getConnection()
    env.assertEqual(conn.execute_command('CF.INFO', 'cf'), before)
    env.assertEqual([conn.execute_command('CF.COUNT', 'cf', seed) for seed in seeds], counts)
    env.assertEqual(conn.execute_command('CF.ADDNX', 'cf', 'seed'), 0)


def test_expansion_limit_batch_and_autocreate_replication():
    env = Env(useSlaves=True, decodeResponses=True, freshEnv=True)
    if env.isCluster():
        env.skip()
    master, slave = env.getConnection(), env.getSlaveConnection()
    # CONFIG SET is local, so the replica must enforce the same module limit.
    for conn in (master, slave):
        conn.execute_command('CONFIG', 'SET', 'cf-max-expansions', 2)
    for command in ('CF.INSERT', 'CF.INSERTNX'):
        key = command.lower()
        master.execute_command('CF.RESERVE', key, 16, 'BUCKETSIZE', 1, 'EXPANSION', 1)
        master.execute_command('CF.ADD', key, 'seed')
        result = master.execute_command(command, key, 'ITEMS',
                                        *['item%d' % i for i in range(100)], 'seed')
        env.assertTrue(any(value == 1 for value in result))
        env.assertTrue(any(isinstance(value, ResponseError) for value in result))
        if command == 'CF.INSERTNX':
            env.assertEqual(result[-1], 0)
        info = master.execute_command('CF.INFO', key)
        env.assertEqual(dict(zip(info[::2], info[1::2]))['Number of filters'], 2)
    for conn in (master, slave):
        conn.execute_command('CONFIG', 'SET', 'cf-max-expansions', 1)
    for command in ('CF.ADD', 'CF.ADDNX', 'CF.INSERT', 'CF.INSERTNX'):
        key = 'new-' + command
        if 'INSERT' in command:
            result = master.execute_command(command, key, 'ITEMS', 'x', 'y')
            env.assertEqual(len(result), 2)
            for error in result:
                env.assertTrue(isinstance(error, ResponseError))
                env.assertEqual(str(error), 'Maximum expansions reached')
        else:
            with env.assertResponseError(contained='Maximum expansions reached'):
                master.execute_command(command, key, 'x')
        env.assertEqual(master.exists(key), 1)
        env.assertEqual(master.execute_command('CF.COUNT', key, 'x'), 0)
    for command in ('CF.INSERT', 'CF.INSERTNX'):
        with env.assertResponseError():
            master.execute_command(command, 'missing', 'NOCREATE', 'ITEMS', 'x')
        env.assertEqual(master.exists('missing'), 0)
    deadline = time.time() + 15
    while master.execute_command('WAIT', 1, 1000) != 1:
        env.assertTrue(time.time() < deadline)
        if time.time() >= deadline:
            return
    keys = ['cf.insert', 'cf.insertnx'] + ['new-' + c for c in
            ('CF.ADD', 'CF.ADDNX', 'CF.INSERT', 'CF.INSERTNX')]
    for key in keys:
        env.assertEqual(slave.exists(key), 1)
        env.assertEqual(master.execute_command('CF.INFO', key), slave.execute_command('CF.INFO', key))
        for item in ['seed', 'x', 'y'] + ['item%d' % i for i in range(100)]:
            env.assertEqual(master.execute_command('CF.COUNT', key, item),
                            slave.execute_command('CF.COUNT', key, item))
