from bench.brushes import mark_clean, mark_issued, read_brush
from bench.issue import create_issue, read_current_issue, record_return
from bench.store import bench_transaction
from workshop_data import Problem, identifier, one
from workshop_http import peer_write


CHANGEOVER_BENCH_SCHEMA = '''
CREATE TABLE IF NOT EXISTS bench_changeovers (
    session TEXT NOT NULL,
    operation TEXT NOT NULL,
    brush TEXT NOT NULL REFERENCES brushes(id),
    glaze TEXT NOT NULL CHECK (glaze = 'blue'),
    red_issue INTEGER NOT NULL,
    cleaning INTEGER NOT NULL UNIQUE,
    blue_fill INTEGER NOT NULL,
    blue_issue INTEGER NOT NULL,
    PRIMARY KEY (session, operation),
    UNIQUE (session)
);
'''


def read_bench_changeover(db, session, operation=None):
    if operation is None:
        return one(db, 'SELECT * FROM bench_changeovers WHERE session = ?', (session,))
    return one(db, 'SELECT * FROM bench_changeovers WHERE session = ? AND operation = ?', (session, operation))


def _public(record):
    if record is None:
        return None
    return {'session': record['session'], 'brush': record['brush'], 'operation': record['operation'],
            'glaze': record['glaze'], 'cleaning': record['cleaning'], 'blue_issue': record['blue_issue'],
            'blue_fill': record['blue_fill'], 'red_issue': record['red_issue']}


def run_changeover(path, teaching_url, session, brush, operation, glaze, pending):
    session = identifier(session, 'session')
    brush = identifier(brush, 'brush')
    operation = identifier(operation, 'operation')
    if identifier(glaze, 'glaze') != 'blue':
        raise Problem(422, 'invalid_glaze', '换色装填的釉种须为 blue')
    if not isinstance(pending, list):
        raise Problem(422, 'invalid_pending', '失答红单须为操作号数组')
    pending = [identifier(value, 'pending') for value in pending]
    if len(set(pending)) != len(pending):
        raise Problem(422, 'invalid_pending', '失答红单号不得重复')

    check = peer_write(teaching_url, '/changeover-check',
                       {'session': session, 'operation': operation, 'glaze': 'blue', 'pending': pending})
    with bench_transaction(path) as db:
        item = read_brush(db, brush)
        if item is None:
            raise Problem(404, 'brush_missing', '未登记此刷具')
        prior = read_bench_changeover(db, session)
        if prior is not None and prior['operation'] != operation:
            raise Problem(409, 'changeover_conflict', '本场已经用另一操作号办理换色')
        if prior is not None:
            record = prior
        else:
            if item['state'] != 'issued' or item['current_issue'] is None:
                raise Problem(409, 'brush_unavailable', '刷具未处于领用状态，不能办理实洗')
            red_issue = read_current_issue(db, item['current_issue'])
            if red_issue is None or red_issue['brush'] != brush or red_issue['session'] != session:
                raise Problem(409, 'return_mismatch', '此刷具的当前领用不属于所填场次')
            if check.get('red_issue') != red_issue['issue']:
                raise Problem(409, 'changeover_conflict', '试涂台登记的红釉领用与备料记录不符')
            record_return(db, red_issue['issue'])
            cleaning = db.execute('INSERT INTO cleanings (issue, brush, session) VALUES (?, ?, ?)',
                                  (red_issue['issue'], brush, session)).lastrowid
            mark_clean(db, brush)
            blue_fill = db.execute('INSERT INTO fills (brush, glaze) VALUES (?, ?)', (brush, 'blue')).lastrowid
            blue_issue = create_issue(db, brush, session, blue_fill)
            mark_issued(db, brush, blue_issue)
            db.execute('''INSERT INTO bench_changeovers
                          (session, operation, brush, glaze, red_issue, cleaning, blue_fill, blue_issue)
                          VALUES (?, ?, ?, 'blue', ?, ?, ?, ?)''',
                       (session, operation, brush, red_issue['issue'], cleaning, blue_fill, blue_issue))
            record = read_bench_changeover(db, session, operation)
    # 无论首次办理还是失答重送，都以原操作号向试涂台确认现场记录；对方同参幂等
    peer_write(teaching_url, '/changeover-confirm', {
        'session': session, 'operation': operation, 'glaze': 'blue', 'brush': brush,
        'cleaning': record['cleaning'], 'blue_issue': record['blue_issue'],
        'blue_fill': record['blue_fill'], 'red_issue': record['red_issue'], 'pending': pending})
    return _public(record)
