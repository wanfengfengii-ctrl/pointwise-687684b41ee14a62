from workshop_data import one


RECEIPT_SCHEMA = '''
CREATE TABLE IF NOT EXISTS receipts (
    session TEXT NOT NULL REFERENCES sessions(id),
    operation TEXT NOT NULL,
    cell INTEGER NOT NULL CHECK (cell > 0),
    brush TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    glaze TEXT NOT NULL DEFAULT 'red' CHECK (glaze IN ('red', 'blue')),
    cleaning INTEGER,
    PRIMARY KEY (session, operation),
    UNIQUE (session, sequence)
);
'''

PUBLIC_KEYS = ('session', 'operation', 'cell', 'brush', 'sequence')
SWITCH_KEYS = PUBLIC_KEYS + ('glaze', 'cleaning')


def migrate_receipts(db):
    columns = {row['name'] for row in db.execute('PRAGMA table_info(receipts)')}
    if not columns:
        return
    if 'glaze' not in columns:
        db.execute("ALTER TABLE receipts ADD COLUMN glaze TEXT NOT NULL DEFAULT 'red'")
    if 'cleaning' not in columns:
        db.execute('ALTER TABLE receipts ADD COLUMN cleaning INTEGER')


def find_receipt(db, session, operation):
    return one(db, '''SELECT session, operation, cell, brush, sequence, glaze, cleaning
                      FROM receipts WHERE session = ? AND operation = ?''', (session, operation))


def record_receipt(db, session, operation, cell, brush, sequence, glaze, cleaning):
    db.execute('''INSERT INTO receipts (session, operation, cell, brush, sequence, glaze, cleaning)
                  VALUES (?, ?, ?, ?, ?, ?, ?)''',
               (session, operation, cell, brush, sequence, glaze, cleaning))
    return find_receipt(db, session, operation)


def public_receipt(receipt, switchable):
    if receipt is None:
        return None
    keys = SWITCH_KEYS if switchable else PUBLIC_KEYS
    return {key: receipt[key] for key in keys}


def same_receipt_input(receipt, cell, brush, glaze):
    return (type(cell) is int and receipt['cell'] == cell and receipt['brush'] == brush
            and receipt['glaze'] == glaze)
