"""Indexed durable replay and terminal result store (pre9, local single writer).

All methods are called inside Market's transaction and lock. No independent
commits: successful task completion and accounting/replay are atomic.
"""
import base64
import json

WINDOW = 86400
ACTIVE_LIMIT = 500
RETAINED_LIMIT = 100_000  # active plus terminal; never evict a live receipt
PER_PRINCIPAL_LIMIT = 100_000  # per replay namespace per 24 h
GLOBAL_LIMIT = 2_000_000  # per replay namespace per 24 h
MARKER = 'CXP pre9 database: older brokers cannot open this state'


def compact(obj):
    return json.dumps(obj, separators=(',', ':'))


class Store:
    def __init__(self, db):
        self.db = db
        for ddl in (
            'CREATE TABLE IF NOT EXISTS market (id INTEGER PRIMARY KEY, body TEXT NOT NULL)',
            'CREATE TABLE IF NOT EXISTS market_v9 (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL, last REAL NOT NULL)',
            '''CREATE TABLE IF NOT EXISTS replay_v9 (
                kind TEXT NOT NULL, key TEXT NOT NULL, principal TEXT NOT NULL,
                at REAL NOT NULL, body TEXT NOT NULL, PRIMARY KEY(kind,key)) WITHOUT ROWID''',
            'CREATE INDEX IF NOT EXISTS replay_v9_expiry ON replay_v9(at)',
            '''CREATE TABLE IF NOT EXISTS counts_v9 (
                kind TEXT NOT NULL, principal TEXT NOT NULL, n INTEGER NOT NULL,
                PRIMARY KEY(kind,principal)) WITHOUT ROWID''',
            '''CREATE TRIGGER IF NOT EXISTS replay_v9_insert AFTER INSERT ON replay_v9 BEGIN
                INSERT INTO counts_v9 VALUES(NEW.kind,NEW.principal,1)
                    ON CONFLICT(kind,principal) DO UPDATE SET n=n+1;
                INSERT INTO counts_v9 VALUES(NEW.kind,'',1)
                    ON CONFLICT(kind,principal) DO UPDATE SET n=n+1;
                END''',
            '''CREATE TRIGGER IF NOT EXISTS replay_v9_delete AFTER DELETE ON replay_v9 BEGIN
                UPDATE counts_v9 SET n=n-1 WHERE kind=OLD.kind AND principal IN (OLD.principal,'');
                DELETE FROM counts_v9 WHERE kind=OLD.kind AND principal IN (OLD.principal,'') AND n=0;
                END''',
            '''CREATE TABLE IF NOT EXISTS terminal_v9 (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, provider TEXT, state TEXT NOT NULL,
                at REAL NOT NULL, body TEXT NOT NULL) WITHOUT ROWID''',
            'CREATE INDEX IF NOT EXISTS terminal_v9_expiry ON terminal_v9(at)',
            'CREATE INDEX IF NOT EXISTS terminal_v9_owner ON terminal_v9(owner,state)',
            'CREATE INDEX IF NOT EXISTS terminal_v9_provider ON terminal_v9(provider,state)',
            '''CREATE TRIGGER IF NOT EXISTS terminal_v9_insert AFTER INSERT ON terminal_v9 BEGIN
                INSERT INTO counts_v9 VALUES('terminal','',1) ON CONFLICT(kind,principal) DO UPDATE SET n=n+1;
                END''',
            '''CREATE TRIGGER IF NOT EXISTS terminal_v9_delete AFTER DELETE ON terminal_v9 BEGIN
                UPDATE counts_v9 SET n=n-1 WHERE kind='terminal' AND principal='';
                DELETE FROM counts_v9 WHERE kind='terminal' AND principal='' AND n=0;
                END''',
        ): db.execute(ddl)

    def load(self):
        """Return active state, prior existence, last serialized active body.

        Migration runs within the caller's single startup transaction. The old
        snapshot is replaced by a non-JSON marker to fail closed on downgrade.
        """
        row = self.db.execute('SELECT body,last FROM market_v9 WHERE id=1').fetchone()
        if row:
            if self.db.execute('SELECT body FROM market WHERE id=1').fetchone() != (MARKER,):
                raise ValueError('Missing pre9 migration marker; restore a consistent database')
            state = json.loads(row[0]); state['last'] = row[1]
            return state, True, row[0]
        old = self.db.execute('SELECT body FROM market WHERE id=1').fetchone()
        if old:
            state = json.loads(old[0])
            for kind in ('replays','pulls'):
                for key, value in state.pop(kind).items():
                    self.put(kind, key, json.loads(key)[0], value)
        else:
            state = {'tasks':{}, 'offers':{}, 'leases':{}, 'last':0}
        self.db.execute('INSERT OR REPLACE INTO market VALUES(1,?)', (MARKER,))
        return state, bool(old), None

    def get(self, kind, key):
        row = self.db.execute('SELECT body FROM replay_v9 WHERE kind=? AND key=?', (kind,key)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, kind, key, principal, value):
        if not principal: raise ValueError('Empty replay principal')
        self.db.execute('INSERT INTO replay_v9 VALUES(?,?,?,?,?)', (kind,key,principal,value['at'],compact(value)))

    def count(self, kind, principal=''):
        row = self.db.execute('SELECT n FROM counts_v9 WHERE kind=? AND principal=?', (kind,principal)).fetchone()
        return row[0] if row else 0

    def full(self, kind, principal):
        return self.count(kind,principal)>=PER_PRINCIPAL_LIMIT or self.count(kind)>=GLOBAL_LIMIT

    def due(self, now):
        bound = now-WINDOW
        return any(self.db.execute(f'SELECT 1 FROM {table} WHERE at<? LIMIT 1', (bound,)).fetchone()
                   for table in ('replay_v9','terminal_v9'))

    def clean(self, now):
        bound = now-WINDOW
        self.db.execute('DELETE FROM replay_v9 WHERE at<?', (bound,))
        self.db.execute('DELETE FROM terminal_v9 WHERE at<?', (bound,))

    def archive(self, t):
        # Terminal results never need executable bytes again. Preserve every
        # wire-visible field, ownership, usage attribution and batch metrics.
        row = {k:v for k,v in t.items() if k != 'request'}
        row['module_bytes'] = len(base64.b64decode(t['request']['module_b64']))
        self.db.execute('INSERT INTO terminal_v9 VALUES(?,?,?,?,?,?)',
                        (t['task_id'],t['owner'],t.get('completed_by'),t['state'],t.get('retention_at',t['terminal']),compact(row)))

    def terminal(self, task_id):
        row = self.db.execute('SELECT body FROM terminal_v9 WHERE id=?', (task_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def terminal_count(self):
        return self.count('terminal')

    def usage(self, principal, role):
        field = 'owner' if role=='federation' else 'provider'
        return dict(self.db.execute(f'SELECT state,count(*) FROM terminal_v9 WHERE {field}=? GROUP BY state',(principal,)))

    def save(self, s, previous):
        body = compact({k:v for k,v in s.items() if k!='last'})
        if previous is None:
            self.db.execute('INSERT INTO market_v9 VALUES(1,?,?)',(body,s['last']))
        elif body != previous:
            self.db.execute('UPDATE market_v9 SET body=?,last=? WHERE id=1',(body,s['last']))
        else:
            self.db.execute('UPDATE market_v9 SET last=? WHERE id=1 AND last<>?',(s['last'],s['last']))
        return body


def inspect(path, check=False):
    """Read-only, consistent snapshot; no credentials or workload contents."""
    import sqlite3
    from pathlib import Path
    path=Path(path).resolve()
    if not path.is_file():raise ValueError('No broker database at this state directory')
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        db.execute('BEGIN')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_v9'").fetchone():
            raise ValueError('Legacy database; stop old broker and back it up before migration')
        row=db.execute('SELECT body,last FROM market_v9 WHERE id=1').fetchone()
        if not row:raise ValueError('No initialized pre9 broker database')
        s=json.loads(row[0]);counts=dict(db.execute("SELECT kind,n FROM counts_v9 WHERE principal=''"))
        def bytes_on_disk(p):
            try:return p.stat().st_size
            except FileNotFoundError:return 0
        result={'storage_schema':'pre9-indexed-history-v1','active_tasks':len(s['tasks']),
            'active_leases':len(s['leases']),'offers':len(s['offers']),
            'terminal_results':counts.get('terminal',0),'pull_records':counts.get('pulls',0),
            'mutation_records':counts.get('replays',0),'retention_seconds':WINDOW,
            'limits':{'active_tasks':ACTIVE_LIMIT,'retained_tasks':RETAINED_LIMIT,'records_per_namespace_per_principal':PER_PRINCIPAL_LIMIT,'records_per_namespace_total':GLOBAL_LIMIT},
            'database_bytes':path.stat().st_size,'wal_bytes':bytes_on_disk(Path(str(path)+'-wal'))}
        if check:result['quick_check']=[x[0] for x in db.execute('PRAGMA quick_check')]
        return result
    finally:db.close()
