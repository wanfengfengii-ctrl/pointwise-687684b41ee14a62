from application.receipts import find_receipt, public_receipt
from application.store import teaching_transaction
from session.changeover import find_pending, read_changeover, resolve_pending
from session.roster import require_session
from workshop_data import Problem, identifier
from workshop_http import peer_read


def reconcile_order(path, bench_url, session, operation):
    session = identifier(session, 'session')
    operation = identifier(operation, 'operation')
    with teaching_transaction(path) as db:
        station = require_session(db, session)
        if not station['switchable']:
            raise Problem(409, 'not_switchable_session', '普通单色场没有待核红单')
        pending = find_pending(db, session, operation)
        if pending is None:
            raise Problem(404, 'pending_missing', '该操作号不在本场失答红单登记内')
        changeover = read_changeover(db, session)
        if pending['outcome'] is not None:
            result = {'session': session, 'operation': operation, 'outcome': pending['outcome']}
            if pending['outcome'] == 'applied':
                result['receipt'] = public_receipt(find_receipt(db, session, operation), True)
            return result
        if changeover is None:
            raise Problem(503, 'changeover_unverified', '换色尚未确认，暂无法核回')
    cleaning = peer_read(bench_url, '/cleaning', cleaning=changeover['cleaning'])
    if not cleaning or cleaning.get('cleaning') != changeover['cleaning']:
        raise Problem(503, 'peer_unavailable', '备料台暂无法证实清洗记录，待核保持不动')
    with teaching_transaction(path) as db:
        pending = find_pending(db, session, operation)
        if pending['outcome'] is not None:
            result = {'session': session, 'operation': operation, 'outcome': pending['outcome']}
            if pending['outcome'] == 'applied':
                result['receipt'] = public_receipt(find_receipt(db, session, operation), True)
            return result
        receipt = find_receipt(db, session, operation)
        if receipt is not None and receipt['glaze'] == 'red':
            resolve_pending(db, session, operation, 'applied', operation)
            return {'session': session, 'operation': operation, 'outcome': 'applied',
                    'receipt': public_receipt(receipt, True)}
        resolve_pending(db, session, operation, 'not_applied', None)
        return {'session': session, 'operation': operation, 'outcome': 'not_applied'}
