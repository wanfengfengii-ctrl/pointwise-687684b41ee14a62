from workshop_data import Problem, identifier, one


CHANGEOVER_SCHEMA = '''
CREATE TABLE IF NOT EXISTS changeovers (
    session TEXT PRIMARY KEY REFERENCES sessions(id),
    operation TEXT NOT NULL,
    glaze TEXT NOT NULL CHECK (glaze = 'blue'),
    cleaning INTEGER NOT NULL,
    blue_issue INTEGER NOT NULL,
    blue_fill INTEGER NOT NULL,
    red_issue INTEGER,
    confirmed INTEGER NOT NULL DEFAULT 1 CHECK (confirmed IN (0, 1))
);
'''

PENDING_SCHEMA = '''
CREATE TABLE IF NOT EXISTS pending_orders (
    session TEXT NOT NULL REFERENCES sessions(id),
    operation TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position > 0),
    outcome TEXT CHECK (outcome IN ('applied', 'not_applied')),
    receipt_operation TEXT,
    PRIMARY KEY (session, operation),
    UNIQUE (session, position)
);
'''


def read_changeover(db, session):
    return one(db, '''SELECT session, operation, glaze, cleaning, blue_issue AS blue_issue,
                             blue_fill AS blue_fill, red_issue AS red_issue, confirmed
                      FROM changeovers WHERE session = ?''', (session,))


def record_changeover(db, session, operation, cleaning, blue_issue, blue_fill, red_issue):
    db.execute('''INSERT INTO changeovers (session, operation, glaze, cleaning, blue_issue, blue_fill, red_issue)
                  VALUES (?, ?, 'blue', ?, ?, ?, ?)''',
               (session, operation, cleaning, blue_issue, blue_fill, red_issue))
    return read_changeover(db, session)


def normalize_pending(values):
    if values is None:
        return []
    if not isinstance(values, list):
        raise Problem(422, 'invalid_pending', '失答红单须为操作号数组')
    if len(values) > 64:
        raise Problem(422, 'invalid_pending', '失答红单数量超出限制')
    ordered = []
    for value in values:
        ordered.append(identifier(value, 'pending'))
    if len(set(ordered)) != len(ordered):
        raise Problem(422, 'invalid_pending', '失答红单号不得重复')
    return ordered


def register_pending(db, session, operations):
    for position, operation in enumerate(operations, 1):
        db.execute('INSERT INTO pending_orders (session, operation, position) VALUES (?, ?, ?)',
                   (session, operation, position))


def list_pending(db, session):
    rows = db.execute('''SELECT operation, position, outcome, receipt_operation
                         FROM pending_orders WHERE session = ? ORDER BY position''', (session,))
    return [dict(row) for row in rows]


def list_open_pending(db, session):
    rows = db.execute('''SELECT operation FROM pending_orders
                         WHERE session = ? AND outcome IS NULL ORDER BY position''', (session,))
    return [row['operation'] for row in rows]


def find_pending(db, session, operation):
    return one(db, '''SELECT session, operation, position, outcome, receipt_operation
                      FROM pending_orders WHERE session = ? AND operation = ?''', (session, operation))


def resolve_pending(db, session, operation, outcome, receipt_operation=None):
    db.execute('UPDATE pending_orders SET outcome = ?, receipt_operation = ? WHERE session = ? AND operation = ?',
               (outcome, receipt_operation, session, operation))
    return find_pending(db, session, operation)
