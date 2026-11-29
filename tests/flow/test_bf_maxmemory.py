import time
from pathlib import Path
from tempfile import TemporaryDirectory

from redis.exceptions import ResponseError
from RLTest import Env


# The backing arrays used here are about 10 MiB. The tests exercise Redis policy
# on ordinary filters and don't rely on pressure on the process or host.
CAPACITY = 8_000_000
LIMIT = 4 * 1024 * 1024
ERROR = 'Insufficient memory to create filter'
ITEM = 'sample'


def _reserve(key, capacity=CAPACITY):
    return ('BF.RESERVE', key, 0.01, capacity, 'NONSCALING')


def _insert(key, capacity=CAPACITY):
    return ('BF.INSERT', key, 'ERROR', 0.01, 'CAPACITY', capacity, 'NONSCALING', 'ITEMS', ITEM)


def _set_limit(conn, limit):
    if not any(module.get(b'name', module.get('name')) in (b'bf', 'bf')
               for module in conn.module_list()):
        raise AssertionError('RedisBloom must be loaded before changing memory policy')
    conn.config_set('maxmemory-policy', 'noeviction')
    conn.config_set('maxmemory', limit)


def _filter_bytes(conn, key, index=0):
    info = conn.execute_command('BF.DEBUG', key)[index + 1]
    return int(info.split()[0].split(b':')[1])


def _create_filters(env, conn):
    env.assertEqual(conn.execute_command(*_reserve('reserved')), b'OK')
    env.assertEqual(conn.execute_command('BF.ADD', 'reserved', ITEM), 1)
    env.assertEqual(conn.execute_command(*_insert('inserted')), [1])
    for key in ('reserved', 'inserted'):
        env.assertTrue(_filter_bytes(conn, key) > LIMIT)


def _check_filters(env, conn):
    for key in ('reserved', 'inserted'):
        env.assertTrue(_filter_bytes(conn, key) > LIMIT)
        env.assertEqual(conn.execute_command('BF.EXISTS', key, ITEM), 1)


def _wait_until(predicate, description):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(f'Timed out waiting for {description}')


def testCreationWithMaxmemory(env):
    env.skipOnCluster()
    env = Env(decodeResponses=False, protocol=2)
    conn = env.getConnection()
    old_limit = conn.config_get('maxmemory')['maxmemory']
    old_policy = conn.config_get('maxmemory-policy')['maxmemory-policy']
    try:
        _set_limit(conn, LIMIT)
        env.assertTrue(conn.info('memory')['used_memory'] < LIMIT)

        env.expect(*_reserve('reserved')).error().contains(ERROR)
        env.expect(*_insert('inserted')).error().contains(ERROR)
        env.assertEqual(conn.exists('reserved', 'inserted'), 0)

        env.expect(*_reserve('small-reserve', 100)).equal(b'OK')
        env.expect(*_insert('small-insert', 100)).equal([1])
        env.expect('BF.INSERT', 'missing', 'NOCREATE', 'ITEMS', ITEM).error()
        env.assertEqual(conn.exists('missing'), 0)

        env.expect('BF.ADD', 'add', ITEM).equal(1)
        env.expect('BF.MADD', 'madd', ITEM, ITEM).equal([1, 0])
        env.expect('BF.INSERT', 'inserted', 'ITEMS', ITEM).equal([1])
        env.expect(*_insert('inserted')).equal([0])
        env.expect(*_reserve('small-reserve')).error().contains('item exists')
        env.assertTrue(conn.set('wrong-type', 'value'))
        env.expect(*_insert('wrong-type')).error().contains('WRONGTYPE')
    finally:
        conn.config_set('maxmemory', old_limit)
        conn.config_set('maxmemory-policy', old_policy)


def testAllocationBoundaryAndConfigUpdates(env):
    env.skipOnCluster()
    env = Env(decodeResponses=False, protocol=2)
    conn = env.getConnection()
    old_limit = conn.config_get('maxmemory')['maxmemory']
    old_policy = conn.config_get('maxmemory-policy')['maxmemory-policy']
    try:
        for create in (_reserve, _insert):
            _set_limit(conn, 0)
            conn.execute_command(*create('probe'))
            allocation = _filter_bytes(conn, 'probe')
            env.assertTrue(allocation > LIMIT)
            conn.delete('probe')

            conn.config_set('maxmemory', allocation - 1)
            env.expect(*create('candidate')).error().contains(ERROR)
            env.assertEqual(conn.exists('candidate'), 0)

            conn.config_set('maxmemory', allocation)
            conn.execute_command(*create('candidate'))
            env.assertEqual(_filter_bytes(conn, 'candidate'), allocation)
            conn.delete('candidate')

            conn.config_set('maxmemory', allocation + 1)
            conn.execute_command(*create('candidate'))
            env.assertEqual(_filter_bytes(conn, 'candidate'), allocation)
            conn.delete('candidate')
    finally:
        conn.config_set('maxmemory', old_limit)
        conn.config_set('maxmemory-policy', old_policy)


def testExistingFilterCanGrow(env):
    env.skipOnCluster()
    env = Env(decodeResponses=False, protocol=2)
    conn = env.getConnection()
    old_limit = conn.config_get('maxmemory')['maxmemory']
    old_policy = conn.config_get('maxmemory-policy')['maxmemory-policy']
    try:
        _set_limit(conn, LIMIT)
        env.expect('BF.RESERVE', 'growing', 0.0001, 200, 'EXPANSION', 8192).equal(b'OK')
        initial_size = _filter_bytes(conn, 'growing')
        replies = conn.execute_command('BF.INSERT', 'growing', 'NOCREATE', 'ITEMS',
                                       *(f'item:{i}' for i in range(250)))
        env.assertEqual(len(replies), 250)
        env.assertEqual(len(conn.execute_command('BF.DEBUG', 'growing')), 3)
        env.assertEqual(_filter_bytes(conn, 'growing'), initial_size)
        env.assertTrue(_filter_bytes(conn, 'growing', index=1) > LIMIT)
    finally:
        conn.config_set('maxmemory', old_limit)
        conn.config_set('maxmemory-policy', old_policy)


def testDumpRestoreWithLowerMaxmemory(env):
    env.skipOnCluster()
    env = Env(decodeResponses=False, protocol=2)
    conn = env.getConnection()
    old_limit = conn.config_get('maxmemory')['maxmemory']
    old_policy = conn.config_get('maxmemory-policy')['maxmemory-policy']
    try:
        _set_limit(conn, 0)
        conn.execute_command(*_insert('source'))
        payload = conn.dump('source')
        conn.delete('source')
        _set_limit(conn, LIMIT)
        env.expect(*_insert('target')).error().contains(ERROR)
        env.expect('RESTORE', 'target', 0, payload).equal(b'OK')
        env.assertTrue(_filter_bytes(conn, 'target') > LIMIT)
        env.expect('BF.EXISTS', 'target', ITEM).equal(1)
    finally:
        conn.config_set('maxmemory', old_limit)
        conn.config_set('maxmemory-policy', old_policy)


def _test_restart(mode):
    with TemporaryDirectory() as directory:
        config = Path(directory) / 'redis.conf'

        def write_config(limit):
            config.write_text(f'maxmemory {limit}\nmaxmemory-policy noeviction\n'
                              'auto-aof-rewrite-percentage 0\n')

        write_config(0)
        env = Env(freshEnv=True, decodeResponses=False, protocol=2, useSlaves=False,
                  useAof=mode != 'rdb', useRdbPreamble=mode == 'mixed-aof',
                  redisConfigFile=str(config))
        try:
            conn = env.getConnection()
            if mode == 'mixed-aof':
                conn.execute_command(*_insert('base'))
            else:
                _create_filters(env, conn)

            if mode == 'rdb':
                conn.save()
            elif mode in ('mixed-aof', 'rewritten-aof'):
                conn.bgrewriteaof()
                _wait_until(
                    lambda: not conn.info('persistence')['aof_rewrite_in_progress'],
                    'AOF rewrite')
                env.assertEqual(conn.info('persistence')['aof_last_bgrewrite_status'], 'ok')
                if mode == 'mixed-aof':
                    _create_filters(env, conn)

            env.stop()
            write_config(LIMIT)
            env.start()
            conn = env.getConnection()
            env.assertEqual(int(conn.config_get('maxmemory')['maxmemory']), LIMIT)
            _check_filters(env, conn)
            if mode == 'mixed-aof':
                env.assertEqual(conn.execute_command('BF.EXISTS', 'base', ITEM), 1)
            env.assertEqual(conn.info('stats')['unexpected_error_replies'], 0)
        finally:
            env.stop()


def testRdbStartupWithLowerMaxmemory(env):
    env.skipOnCluster()
    _test_restart('rdb')


def testAofCommandReplayWithLowerMaxmemory(env):
    env.skipOnCluster()
    _test_restart('command-aof')


def testRewrittenAofWithLowerMaxmemory(env):
    env.skipOnCluster()
    _test_restart('rewritten-aof')


def testMixedAofWithLowerMaxmemory(env):
    env.skipOnCluster()
    _test_restart('mixed-aof')


def testReplicationWithDifferentMaxmemory(env):
    env.skipOnCluster()
    env.skipOnAOF()
    env = Env(useSlaves=True, freshEnv=True, decodeResponses=False, protocol=2)
    primary, replica = env.getConnection(), env.getSlaveConnection()
    _wait_until(lambda: replica.info('replication')['master_link_status'] == 'up',
                'replica to connect')
    _set_limit(primary, 0)
    _set_limit(replica, LIMIT)
    env.assertTrue(replica.info('memory')['used_memory'] < LIMIT)
    _create_filters(env, primary)
    env.assertEqual(primary.wait(1, 5000), 1)
    _check_filters(env, replica)
    env.assertEqual(replica.info('stats')['unexpected_error_replies'], 0)


def testMigrateWithDifferentMaxmemory(env):
    env.skipOnCluster()
    env.skipOnAOF()
    env.skipOnUnixSocket()
    env = Env(useSlaves=True, freshEnv=True, decodeResponses=False, protocol=2)
    source, target = env.getConnection(), env.getSlaveConnection()
    _wait_until(lambda: target.info('replication')['master_link_status'] == 'up',
                'replica to connect')
    target.execute_command('REPLICAOF', 'NO', 'ONE')
    _set_limit(source, 0)
    _set_limit(target, LIMIT)
    source.execute_command(*_insert('migrated'))
    host = target.connection_pool.connection_kwargs['host']
    port = target.connection_pool.connection_kwargs['port']
    env.assertEqual(source.execute_command('MIGRATE', host, port, 'migrated', 0, 5000), b'OK')
    env.assertEqual(source.exists('migrated'), 0)
    env.assertEqual(target.execute_command('BF.EXISTS', 'migrated', ITEM), 1)
    env.assertTrue(_filter_bytes(target, 'migrated') > LIMIT)


def testFullReplicationSyncWithLowerMaxmemory(env):
    env.skipOnCluster()
    env.skipOnAOF()
    with TemporaryDirectory() as directory:
        config = Path(directory) / 'redis.conf'
        config.write_text(f'maxmemory {LIMIT}\nrepl-diskless-sync-delay 0\n')
        env = Env(useSlaves=True, freshEnv=True, decodeResponses=False, protocol=2,
                  enableDebugCommand=True, redisConfigFile=str(config))
        try:
            primary, replica = env.getConnection(), env.getSlaveConnection()
            _wait_until(lambda: replica.info('replication')['master_link_status'] == 'up',
                        'initial replica sync')
            full_syncs = primary.info('stats')['sync_full']
            env.stop(masters=False)
            _set_limit(primary, 0)
            _create_filters(env, primary)
            primary.execute_command('DEBUG', 'CHANGE-REPL-ID')
            env.start(masters=False)
            replica = env.getSlaveConnection()
            _wait_until(lambda: replica.info('replication')['master_link_status'] == 'up',
                        'replica full sync')
            env.assertEqual(primary.info('stats')['sync_full'], full_syncs + 1)
            env.assertEqual(int(replica.config_get('maxmemory')['maxmemory']), LIMIT)
            _check_filters(env, replica)
        finally:
            env.stop()


def testRejectedCreationsAreNotReplicated(env):
    env.skipOnCluster()
    env.skipOnAOF()
    env = Env(useSlaves=True, freshEnv=True, decodeResponses=False, protocol=2)
    primary, replica = env.getConnection(), env.getSlaveConnection()
    _wait_until(lambda: replica.info('replication')['master_link_status'] == 'up',
                'replica to connect')
    _set_limit(replica, 0)
    _set_limit(primary, LIMIT)
    env.assertTrue(primary.info('memory')['used_memory'] < LIMIT)
    env.expect(*_reserve('reserved')).error().contains(ERROR)
    env.expect(*_insert('inserted')).error().contains(ERROR)
    env.assertTrue(primary.set('marker', ITEM))
    env.assertEqual(primary.wait(1, 5000), 1)
    env.assertEqual(replica.get('marker'), ITEM.encode())
    env.assertEqual(primary.exists('reserved', 'inserted'), 0)
    env.assertEqual(replica.exists('reserved', 'inserted'), 0)


def testCommandGuardInTransactionAndScript(env):
    env.skipOnCluster()
    env = Env(freshEnv=True, decodeResponses=False, protocol=2)
    conn = env.getConnection()
    old_limit = conn.config_get('maxmemory')['maxmemory']
    old_policy = conn.config_get('maxmemory-policy')['maxmemory-policy']
    try:
        _set_limit(conn, LIMIT)
        with conn.pipeline(transaction=True) as transaction:
            transaction.execute_command(*_reserve('transaction'))
            result = transaction.execute(raise_on_error=False)[0]
        env.assertTrue(isinstance(result, ResponseError))
        env.assertContains(ERROR, str(result))
        env.expect('EVAL', 'return redis.call(unpack(ARGV))', 0,
                   *_insert('script')).error().contains(ERROR)
        env.assertEqual(conn.exists('transaction', 'script'), 0)
    finally:
        conn.config_set('maxmemory', old_limit)
        conn.config_set('maxmemory-policy', old_policy)
