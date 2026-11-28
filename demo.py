import json
from contextlib import ExitStack, contextmanager
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

from application.server import TeachingRequestHandler, build_teaching_server
from bench.server import BenchRequestHandler, build_bench_server
from tests.wire import WireControl
from workshop_data import read_sample
from workshop_http import open_local, path_with_query


def origin(server):
    return f'http://127.0.0.1:{server.server_port}'


def stop_server(server, thread):
    server.shutdown()
    thread.join()


@contextmanager
def running_workshop(directory, *, teaching_handler=TeachingRequestHandler, bench_handler=BenchRequestHandler):
    root = Path(directory)
    with ExitStack() as stack:
        teaching = stack.enter_context(build_teaching_server(root / 'teaching.sqlite3', 0, handler=teaching_handler))
        bench = stack.enter_context(build_bench_server(root / 'bench.sqlite3', 0, origin(teaching), handler=bench_handler))
        teaching.peer = origin(bench)
        for station in (teaching, bench):
            thread = Thread(target=station.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
            thread.start()
            stack.callback(stop_server, station, thread)
        yield origin(teaching), origin(bench)


def request(base, route, *, query=None, fields=None, page=False, form_body=False):
    endpoint = base + path_with_query(route if page else '/api' + route, **(query or {}))
    headers = {}
    body = None
    if fields is not None:
        if form_body or page:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
            body = urlencode(fields).encode('ascii')
        else:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(fields).encode('utf-8')
    try:
        response = open_local(Request(endpoint, data=body, headers=headers), timeout=12)
    except HTTPError as error:
        response = error
    with response:
        raw = response.read().decode('utf-8')
        return response.status, raw if page else json.loads(raw)


def expect(response, status):
    actual, payload = response
    if actual != status:
        raise AssertionError(f'HTTP {actual}，预期 {status}，结果 {payload!r}')
    return payload


def monochrome_demo():
    sample = read_sample()
    job = sample['class']
    session, glaze = job['session'], job['glaze']
    brush, revision = sample['brush']['brush'], sample['panel']['revision']
    with TemporaryDirectory(prefix='pottery-demo-') as directory:
        with running_workshop(directory) as (teaching, bench):
            release_form = {'revision': revision, 'glaze': glaze, 'targets': ','.join(map(str, job['targets']))}
            release = expect(request(teaching, '/release', fields=release_form, form_body=True), 201)
            expect(request(teaching, '/session', fields={'session': session, 'desk': job['desk']}, page=True), 201)
            issue = expect(request(bench, '/load', fields={'session': session, 'glaze': glaze, 'brush': brush},
                                   form_body=True), 201)
            expect(request(teaching, '/open', fields={'session': session, 'release': release['release'], 'issue': issue['issue']},
                           page=True), 200)
            workbench = expect(request(teaching, '/workbench', query={'session': session}, page=True), 200)
            if '目标格 1, 2' not in workbench or '红釉' not in workbench:
                raise AssertionError(workbench)
            for operation, cell in (('A2', 2), ('A1', 1)):
                expect(request(teaching, '/apply', fields={'session': session, 'cell': cell,
                                                         'brush': brush, 'operation': operation}, page=True), 200)
            receipt = expect(request(teaching, '/receipt', query={'session': session, 'operation': 'A2'}), 200)
            if (receipt['sequence'], receipt['cell']) != (1, 2):
                raise AssertionError(receipt)
            review = expect(request(teaching, '/review', query={'session': session}), 200)
            book = expect(request(teaching, '/finish', fields={'session': session, 'notes': job['notes']}, form_body=True), 201)
            expect(request(bench, '/clean', fields={'session': session, 'brush': brush}, page=True), 201)
        with running_workshop(directory) as (teaching, bench):
            recovered = expect(request(teaching, '/book', query={'book': book['book']}), 200)
            returned_brush = expect(request(bench, '/brush', query={'brush': brush}), 200)
        expected = {'targets': [1, 2], 'covered': [1, 2], 'missing': [], 'coverage': 2, 'stroke_cells': [2, 1]}
        actual = {'targets': review['release']['targets'], 'covered': review['covered'], 'missing': review['missing'],
                  'coverage': review['coverage'], 'stroke_cells': [stroke['cell'] for stroke in review['strokes']]}
        downstream_expected = {'same_book': True, 'operations': ['A2', 'A1'], 'brush_state': 'clean'}
        downstream_actual = {'same_book': recovered == book, 'operations': [stroke['operation'] for stroke in recovered['strokes']],
                             'brush_state': returned_brush['state']}
        if actual != expected or downstream_actual != downstream_expected:
            raise AssertionError((actual, downstream_actual))
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'V8', 'input': {'revision': revision, 'selected': job['targets'], 'strokes': [['A2', 2], ['A1', 1]]},
            'expected': expected, 'actual': actual, 'downstream_expected': downstream_expected,
            'downstream_actual': downstream_actual,
            'code_paths': ['design/targets.py', 'application/strokes.py', 'application/order.py',
                           'review/coverage.py', 'review/eligibility.py', 'review/book.py', 'bench/cleanup.py'],
            'oracle': '手算原稿顺序下覆盖格是 1、2，各一格。台上先涂 2 后涂 1，所以册内 A2 在 A1 前。'
        }, ensure_ascii=False))


def open_switchable_session(teaching, bench, session):
    release = expect(request(teaching, '/release',
                             fields={'revision': 'D1', 'glaze': 'red', 'targets': [1, 2]}), 201)
    expect(request(teaching, '/session', fields={'session': session, 'desk': '南窗一桌'}), 201)
    issue = expect(request(bench, '/load',
                           fields={'brush': 'P', 'session': session, 'glaze': 'red'}), 201)
    expect(request(teaching, '/open', fields={'session': session, 'release': release['release'],
                                              'issue': issue['issue'], 'switchable': True}), 200)
    return release, issue


def changeover_demo_late_r2(teaching, bench, teaching_wire):
    # CHANGEOVER.md 第 1-3 步：R1 实涂失答、R2 扣在到场前、蓝单先办
    session = 'S1'
    open_switchable_session(teaching, bench, session)
    with teaching_wire.lose_response('POST', '/apply', operation='R1') as lost:
        try:
            request(teaching, '/apply', page=True,
                    fields={'session': session, 'operation': 'R1', 'cell': 1, 'brush': 'P', 'glaze': 'red'})
            raise AssertionError('R1 的成功回包应被丢弃')
        except RemoteDisconnected:
            pass
        if not lost.entered.wait(5):
            raise AssertionError('未捕获 R1 失答')
    late_box = {}

    def deliver_r2():
        late_box['response'] = request(teaching, '/apply',
                                       fields={'session': session, 'operation': 'R2', 'cell': 2,
                                               'brush': 'P', 'glaze': 'red'})

    with teaching_wire.hold('POST', '/apply', operation='R2') as gate:
        thread = Thread(target=deliver_r2)
        thread.start()
        if not gate.entered.wait(5):
            raise AssertionError('R2 请求未能被扣住')
        changeover = expect(request(bench, '/changeover', fields={
            'session': session, 'brush': 'P', 'operation': 'C1', 'glaze': 'blue',
            'pending': ['R1', 'R2']}), 200)
    thread.join(5)
    if late_box['response'][0] != 409 or late_box['response'][1]['error'] != 'red_stroke_closed':
        raise AssertionError(late_box)
    # 同号同参续办只对应同一次清洗；改报待核集合 409
    again = expect(request(bench, '/changeover', fields={
        'session': session, 'brush': 'P', 'operation': 'C1', 'glaze': 'blue',
        'pending': ['R2', 'R1']}), 200)
    if again['cleaning'] != changeover['cleaning']:
        raise AssertionError('同号续办不应重复实洗')
    changed = request(bench, '/changeover', fields={
        'session': session, 'brush': 'P', 'operation': 'C1', 'glaze': 'blue', 'pending': ['R9']})
    if changed[0] != 409:
        raise AssertionError(changed)
    # R1 同参复领与原执一致；原号改蓝 409
    r1 = expect(request(teaching, '/receipt', query={'session': session, 'operation': 'R1'}), 200)
    reclaimed = expect(request(teaching, '/apply', fields={
        'session': session, 'operation': 'R1', 'cell': 1, 'brush': 'P', 'glaze': 'red'}), 200)
    if reclaimed != r1:
        raise AssertionError('同参复领结果须与原执一致')
    if request(teaching, '/apply', fields={
            'session': session, 'operation': 'R1', 'cell': 1, 'brush': 'P', 'glaze': 'blue'})[0] != 409:
        raise AssertionError('R1 原号改报蓝釉应返回 409')
    # 蓝单先办，待核不阻挡；格位齐也不能签册
    b1 = expect(request(teaching, '/apply', fields={
        'session': session, 'operation': 'B1', 'cell': 2, 'brush': 'P', 'glaze': 'blue'}), 200)
    review = expect(request(teaching, '/review', query={'session': session}), 200)
    if review['pending'] != ['R1', 'R2'] or review['coverage'] != 1:
        raise AssertionError(review)
    blocked = request(teaching, '/finish', fields={'session': session, 'notes': '待核中'})
    if blocked[0] != 409 or blocked[1]['pending'] != ['R1', 'R2']:
        raise AssertionError(blocked)
    expect(request(teaching, '/apply', fields={
        'session': session, 'operation': 'B2', 'cell': 1, 'brush': 'P', 'glaze': 'blue'}), 200)
    full = expect(request(teaching, '/review', query={'session': session}), 200)
    if full['coverage'] != 2 or request(teaching, '/finish',
                                        fields={'session': session, 'notes': '齐格仍待核'})[0] != 409:
        raise AssertionError('待核未清即使格位齐也不能签册')
    # 先核 R2 再核 R1，笔序仍按实涂顺序
    r2_result = expect(request(teaching, '/reconcile',
                               fields={'session': session, 'operation': 'R2'}), 200)
    r1_result = expect(request(teaching, '/reconcile',
                               fields={'session': session, 'operation': 'R1'}), 200)
    if (r2_result['outcome'], r1_result['outcome']) != ('not_applied', 'applied'):
        raise AssertionError((r2_result, r1_result))
    if r1_result['receipt'] != r1:
        raise AssertionError('applied 核回须带原红釉原执')
    book = expect(request(teaching, '/finish',
                          fields={'session': session, 'notes': '换色结册'}), 201)
    if [(s['operation'], s['glaze'], s['cleaning']) for s in book['strokes']] != [
            ('R1', 'red', None), ('B1', 'blue', changeover['cleaning']),
            ('B2', 'blue', changeover['cleaning'])]:
        raise AssertionError(book)
    return {'case_id': 'CO1', 'session': session, 'changeover': changeover, 'r1_receipt': r1,
            'b1_receipt': b1, 'reconciled': {'R1': 'applied', 'R2': 'not_applied'},
            'book': book['book'],
            'book_strokes': [{'operation': s['operation'], 'cell': s['cell'], 'glaze': s['glaze'],
                              'cleaning': s['cleaning']} for s in book['strokes']],
            'oracle': 'R1 已实涂失答，核回 applied；R2 实洗后才到，核回 not_applied。蓝单先办，册按实涂顺序 R1、B1、B2。'}


def changeover_demo_r2_applied(teaching, bench, teaching_wire):
    # CHANGEOVER.md 第 4 步：R2 在实洗前实际涂成，成功回包也可丢弃
    session = 'S2'
    open_switchable_session(teaching, bench, session)
    expect(request(teaching, '/apply', fields={
        'session': session, 'operation': 'R1', 'cell': 1, 'brush': 'P', 'glaze': 'red'}), 200)
    with teaching_wire.lose_response('POST', '/apply', operation='R2') as lost:
        try:
            request(teaching, '/apply', page=True, fields={
                'session': session, 'operation': 'R2', 'cell': 2, 'brush': 'P', 'glaze': 'red'})
            raise AssertionError('R2 的成功回包应被丢弃')
        except RemoteDisconnected:
            pass
        if not lost.entered.wait(5):
            raise AssertionError('未捕获 R2 失答')
    changeover = expect(request(bench, '/changeover', fields={
        'session': session, 'brush': 'P', 'operation': 'C1', 'glaze': 'blue',
        'pending': ['R1', 'R2']}), 200)
    b1 = expect(request(teaching, '/apply', fields={
        'session': session, 'operation': 'B1', 'cell': 2, 'brush': 'P', 'glaze': 'blue'}), 200)
    r2 = expect(request(teaching, '/receipt', query={'session': session, 'operation': 'R2'}), 200)
    expect(request(teaching, '/reconcile', fields={'session': session, 'operation': 'R2'}), 200)
    expect(request(teaching, '/reconcile', fields={'session': session, 'operation': 'R1'}), 200)
    book = expect(request(teaching, '/finish', fields={'session': session, 'notes': 'R2 实洗前已涂'}), 201)
    if [s['operation'] for s in book['strokes']] != ['R1', 'R2', 'B1']:
        raise AssertionError(book)
    if any(s['cleaning'] != changeover['cleaning'] for s in book['strokes'] if s['glaze'] == 'blue'):
        raise AssertionError('蓝笔都须指向 C1 的实际清洗号')
    return {'case_id': 'CO2', 'session': session, 'changeover': changeover, 'r2_receipt': r2,
            'b1_receipt': b1, 'book': book['book'],
            'book_strokes': [{'operation': s['operation'], 'cell': s['cell'], 'glaze': s['glaze'],
                              'cleaning': s['cleaning']} for s in book['strokes']],
            'oracle': 'R2 实洗前已涂，核回原红釉实执；蓝单仍可先办，册按 R1、R2、B1 排列，蓝笔同指 C1 清洗号。'}


def changeover_demo():
    results = []
    reopen = {}
    for runner in (changeover_demo_late_r2, changeover_demo_r2_applied):
        teaching_wire = WireControl()
        with TemporaryDirectory(prefix='pottery-changeover-') as directory:
            with running_workshop(
                    directory,
                    teaching_handler=teaching_wire.handler(TeachingRequestHandler),
                    bench_handler=BenchRequestHandler) as (teaching, bench):
                result = runner(teaching, bench, teaching_wire)
                book_number = result['book']
            # 重开两台沿用原两库，按原册号回查
            with running_workshop(directory) as (teaching, bench):
                recovered = expect(request(teaching, '/book', query={'book': book_number}), 200)
                expected_operations = [stroke['operation'] for stroke in result['book_strokes']]
                if [stroke['operation'] for stroke in recovered['strokes']] != expected_operations:
                    raise AssertionError('重开后册内笔序改变')
                reopen[result['case_id']] = [stroke['operation'] for stroke in recovered['strokes']]
        results.append(result)
    for result in results:
        print('POINTWISE_SCENARIO ' + json.dumps(result, ensure_ascii=False))
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'CO3', 'reopen_lookup': reopen,
        'oracle': '两台重开沿用原库，原册号回查的笔序、釉色和清洗出处与签出时一致。'}, ensure_ascii=False))


def main():
    monochrome_demo()
    changeover_demo()


if __name__ == '__main__':
    main()
