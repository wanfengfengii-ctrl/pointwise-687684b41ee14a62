from application.order import next_stroke_sequence
from application.receipts import find_receipt, public_receipt, record_receipt, same_receipt_input
from application.store import teaching_transaction
from design.release import read_release
from session.changeover import read_changeover
from session.roster import require_session
from workshop_data import Problem, identifier


def check_glaze(value):
    if value is None:
        return 'red'
    value = identifier(value, 'glaze')
    if value not in ('red', 'blue'):
        raise Problem(422, 'invalid_glaze', '釉种须为 red 或 blue')
    return value


def apply_stroke(path, session, cell, brush, operation, glaze=None):
    session = identifier(session, 'session')
    operation = identifier(operation, 'operation')
    glaze = check_glaze(glaze)
    with teaching_transaction(path) as db:
        original = find_receipt(db, session, operation)
        if original is not None:
            if not same_receipt_input(original, cell, brush, glaze):
                raise Problem(409, 'operation_conflict', '该操作号已经用于另一组格位或刷具')
            station = require_session(db, session)
            return public_receipt(original, bool(station['switchable']))
        station = require_session(db, session)
        if station['state'] != 'open':
            raise Problem(409, 'session_not_open', '现场未开放首次试涂')
        sheet = read_release(db, station['release'])
        if type(cell) is not int or cell not in sheet['targets']:
            raise Problem(422, 'cell_not_target', '试涂格须属于本场冻结的目标格')
        if brush != station['brush']:
            raise Problem(409, 'brush_mismatch', '须使用本场领用的刷具')
        changeover = read_changeover(db, session) if station['switchable'] else None
        if not station['switchable'] and glaze != 'red':
            raise Problem(409, 'glaze_mismatch', '普通单色场只办理原冻结釉色')
        if station['switchable'] and changeover is None and glaze != 'red':
            raise Problem(409, 'glaze_unavailable', '实洗装蓝尚未确认，蓝釉暂不可用')
        if changeover is not None and glaze == 'red':
            raise Problem(409, 'red_stroke_closed', '实洗之后尚未实涂的红单不再受理首次实涂')
        cleaning = changeover['cleaning'] if changeover is not None and glaze == 'blue' else None
        sequence = next_stroke_sequence(db, session)
        receipt = record_receipt(db, session, operation, cell, brush, sequence, glaze, cleaning)
        return public_receipt(receipt, bool(station['switchable']))