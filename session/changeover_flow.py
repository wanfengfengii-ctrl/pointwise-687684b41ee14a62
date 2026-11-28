from application.store import teaching_transaction
from session.changeover import (list_open_pending, list_pending, normalize_pending, read_changeover,
                                record_changeover, register_pending)
from session.roster import require_session
from workshop_data import Problem, identifier


def _blue(value):
    value = identifier(value, 'glaze')
    if value != 'blue':
        raise Problem(422, 'invalid_glaze', '换色装填的釉种须为 blue')
    return value


def precheck_changeover(path, session, operation, glaze, pending):
    session = identifier(session, 'session')
    operation = identifier(operation, 'operation')
    _blue(glaze)
    pending = normalize_pending(pending)
    with teaching_transaction(path, write=False) as db:
        station = require_session(db, session)
        if not station['switchable']:
            raise Problem(409, 'not_switchable_session', '本场不是换色场，不能办理同场换釉')
        if station['state'] != 'open':
            raise Problem(409, 'session_not_open', '只有开放场次可以办理换色')
        existing = read_changeover(db, session)
        if existing is not None:
            if existing['operation'] != operation:
                raise Problem(409, 'changeover_conflict', '本场换色操作号与已办记录不符')
            if set(list_open_pending(db, session)) != set(pending):
                raise Problem(409, 'changeover_conflict', '换色待核红单集合与已办记录不符')
        return {
            'session': session, 'switchable': 1, 'state': station['state'], 'brush': station['brush'],
            'red_issue': station['issue'], 'red_fill': station['fill'],
            'changeover': existing, 'pending': pending,
        }


def confirm_changeover(path, payload):
    session = identifier(payload.get('session'), 'session')
    operation = identifier(payload.get('operation'), 'operation')
    glaze = _blue(payload.get('glaze'))
    brush = identifier(payload.get('brush'), 'brush')
    cleaning = payload.get('cleaning')
    blue_issue = payload.get('blue_issue')
    blue_fill = payload.get('blue_fill')
    red_issue = payload.get('red_issue')
    for name, value in (('cleaning', cleaning), ('blue_issue', blue_issue),
                        ('blue_fill', blue_fill), ('red_issue', red_issue)):
        if type(value) is not int or value <= 0:
            raise Problem(422, 'invalid_integer', f'{name} 须为正整数')
    pending = normalize_pending(payload.get('pending'))
    with teaching_transaction(path) as db:
        station = require_session(db, session)
        if not station['switchable'] or station['state'] != 'open':
            raise Problem(409, 'changeover_unavailable', '换色场须处于开放状态')
        existing = read_changeover(db, session)
        if existing is not None:
            if (existing['operation'], existing['cleaning'], existing['blue_issue'],
                    existing['blue_fill'], existing['red_issue']) != (
                    operation, cleaning, blue_issue, blue_fill, red_issue):
                raise Problem(409, 'changeover_conflict', '本场换色已按另一组参数办理')
            if station['brush'] != brush or station['issue'] != blue_issue:
                raise Problem(409, 'changeover_conflict', '刷具或蓝釉领用与现场记录不符')
            return existing
        if station['brush'] != brush or station['issue'] != red_issue:
            raise Problem(409, 'changeover_conflict', '刷具或红釉领用与现场记录不符')
        record = record_changeover(db, session, operation, cleaning, blue_issue, blue_fill, red_issue)
        register_pending(db, session, pending)
        db.execute('UPDATE sessions SET issue_id = ?, fill_id = ? WHERE id = ?', (blue_issue, blue_fill, session))
        station = require_session(db, session)
        return {'changeover': record, 'session': station, 'pending': list_pending(db, session)}
