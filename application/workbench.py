from html import escape

from design.release import read_release
from session.changeover import read_changeover
from session.roster import require_session
from workshop_http import form, link


STATE_LABELS = {'pending': '待备料', 'open': '开放试涂', 'closed': '已关闭'}


def build_workbench_view(db, session):
    station = require_session(db, session)
    release = read_release(db, station['release']) if station['release'] is not None else None
    changeover = read_changeover(db, session) if station['switchable'] else None
    if not station['switchable']:
        glazes = ['red']
    elif changeover is not None:
        glazes = ['blue']
    else:
        glazes = ['red']
    return {'session': station, 'release': release, 'changeover': changeover, 'available_glazes': glazes}


def render_workbench(view):
    station, release = view['session'], view['release']
    session = station['session']
    switchable = bool(station['switchable'])
    heading = (f'<section><h2>试涂场 {escape(session)}</h2>'
               + ('<p>同场换色场</p>' if switchable else '')
               + f'<p>{escape(station["desk"])} · {STATE_LABELS[station["state"]]}</p>')
    if release is None:
        return heading + '<p>完成装填、领刷及开场后可查看任务。</p></section>'
    grid = ', '.join(str(cell) for cell in release['targets'])
    brush = station['brush']
    changeover = view['changeover']
    glaze_line = f'<p>{escape(release["glaze_label"])} · 刷具 {escape(brush)}</p>'
    if switchable and changeover is not None:
        glaze_line += (f'<p>实洗装蓝已确认 · 清洗任次 {escape(str(changeover["cleaning"]))} · '
                       f'蓝釉领用 {escape(str(changeover["blue_issue"]))}</p>')
    summary = (f'<p>修订 {escape(release["revision"])} · 目标格 {grid}</p>' + glaze_line
               + f'<p>{link("/review", "打开本场讲评", session=session)}</p></section>')
    if station['state'] != 'open':
        actions = ''
    elif switchable:
        glazes = view['available_glazes']
        actions = f'<p>当前可用釉色：{escape("、".join(glazes))}（生成试涂页时所见釉种）</p>'
        for glaze in glazes:
            label_name = '蓝釉' if glaze == 'blue' else '红釉'
            actions += form(f'确认实涂或复领原执 · {label_name}', '/apply',
                            (('cell', '试格', release['targets'][0]), ('brush', '刷具', brush),
                             ('operation', '操作号', '')),
                            hidden={'session': session, 'glaze': glaze})
    else:
        actions = form('确认实涂或复领原执', '/apply',
                       (('cell', '试格', release['targets'][0]), ('brush', '刷具', brush), ('operation', '操作号', '')),
                       hidden={'session': session})
    actions += form('按原号查执', '/receipt', (('operation', '操作号', ''),),
                    hidden={'session': session}, method='get')
    return heading + summary + actions
