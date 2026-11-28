from http.client import RemoteDisconnected

from demo import request
from tests.support import WorkshopTest


class ChangeoverSetupTests(WorkshopTest):
    def test_switchable_open_shows_current_glazes(self):
        self.prepare(switchable=True)
        view = self.call('teaching', '/workbench', query={'session': 'S1'})
        self.assertEqual(1, view['session']['switchable'])
        self.assertEqual(['red'], view['available_glazes'])
        self.assertIsNone(view['changeover'])
        page = self.call('teaching', '/workbench', query={'session': 'S1'}, page=True)
        self.assertIn('name="glaze" value="red"', page)
        self.assertNotIn('name="glaze" value="blue"', page)
        self.assertIn('当前可用釉色', page)
        # 实洗装蓝确认后，试涂页只剩蓝釉表单
        self.changeover()
        after = self.call('teaching', '/workbench', query={'session': 'S1'})
        self.assertEqual(['blue'], after['available_glazes'])
        blue_page = self.call('teaching', '/workbench', query={'session': 'S1'}, page=True)
        self.assertIn('name="glaze" value="blue"', blue_page)
        self.assertNotIn('name="glaze" value="red"', blue_page)

    def test_normal_session_has_no_switchable_payload(self):
        self.prepare()
        view = self.call('teaching', '/workbench', query={'session': 'S1'})
        self.assertEqual(0, view['session']['switchable'])
        self.assertEqual(['red'], view['available_glazes'])
        self.assertNotIn('changeover', self.call('teaching', '/review', query={'session': 'S1'}))
        self.assertEqual('glaze_mismatch', self.apply('B', 1, 409, glaze='blue')['error'])
        self.assertEqual(0, self.count('receipts'))

    def test_blue_before_wash_rejected(self):
        self.prepare(switchable=True)
        error = self.apply('B1', 1, 409, glaze='blue')
        self.assertEqual('glaze_unavailable', error['error'])
        page = self.apply('B1', 1, 409, glaze='blue', page=True)
        self.assertIn('蓝釉暂不可用', page)
        self.assertEqual(0, self.count('receipts'))

    def test_changeover_requires_switchable_session(self):
        self.prepare()
        error = self.changeover(status=409)
        self.assertEqual('not_switchable_session', error['error'])
        self.assertEqual(0, self.count('cleanings'))


class ChangeoverDrillTests(WorkshopTest):
    def test_lost_red_receipt_interleaved_with_blue_first(self):
        # CHANGEOVER.md 第 1-3 步：R1 实涂失答、R2 迟到、蓝单先办、待核拒签、再核回结册
        self.prepare(switchable=True)
        with self.teaching_wire.lose_response('POST', '/apply', operation='R1') as lost:
            with self.assertRaises(RemoteDisconnected):
                request(self.teaching, '/apply', page=True,
                        fields=self.stroke_fields('R1', 1, glaze='red'))
            self.assertTrue(lost.entered.is_set())
        late_box = {}

        def deliver_late():
            late_box['response'] = request(
                self.teaching, '/apply', fields=self.stroke_fields('R2', 2, glaze='red'))

        with self.teaching_wire.hold('POST', '/apply', operation='R2') as gate:
            # R2 表单已保存但请求扣住，尚未到达现场
            import threading
            late = threading.Thread(target=deliver_late)
            late.start()
            self.assertTrue(gate.entered.wait(5))

            changeover = self.changeover(pending=['R1', 'R2'])
            self.assertEqual(('S1', 'P', 'C1', 'blue'),
                             (changeover['session'], changeover['brush'], changeover['operation'], changeover['glaze']))
            self.assertEqual(1, changeover['cleaning'])
        late.join(5)
        self.assertFalse(late.is_alive())

        # 迟到的 R2 红单被拒，无实涂原执；旧表单再送同样 409
        self.assertEqual((409, 'red_stroke_closed'),
                         (late_box['response'][0], late_box['response'][1]['error']))
        late_error = self.apply('R2', 2, 409, glaze='red')
        self.assertEqual('red_stroke_closed', late_error['error'])
        self.assertEqual('receipt_missing', self.call(
            'teaching', '/receipt', 404, query={'session': 'S1', 'operation': 'R2'})['error'])

        # R1 已办红单按原号同参复领，结果与首次一致，且不重复实涂
        r1 = self.call('teaching', '/receipt', query={'session': 'S1', 'operation': 'R1'})
        self.assertEqual(('red', None, 1, 1), (r1['glaze'], r1['cleaning'], r1['sequence'], r1['cell']))
        self.assertEqual(r1, self.apply('R1', 1, glaze='red'))
        self.assertEqual(1, self.count('receipts'))
        # R1 原号改报蓝釉 -> 409，记录不动
        self.assertEqual('operation_conflict', self.apply('R1', 1, 409, glaze='blue')['error'])

        # 蓝单先办：讲评待核不阻挡
        b1 = self.apply('B1', 2, glaze='blue')
        self.assertEqual(('blue', 1), (b1['glaze'], b1['cleaning']))
        review = self.call('teaching', '/review', query={'session': 'S1'})
        self.assertEqual((['R1', 'R2'], 1, [2], [1], ['B1']),
                         (review['pending'], review['coverage'], review['covered'], review['missing'],
                          [stroke['operation'] for stroke in review['strokes']]))

        # 待核未清即使格位齐也不能签册
        blocked = self.finish(status=409)
        self.assertEqual('pending_unresolved', blocked['error'])
        self.assertEqual(['R1', 'R2'], blocked['pending'])

        # 蓝笔补齐另一格，覆盖达到 2 仍须拒签
        self.apply('B2', 1, glaze='blue')
        full = self.call('teaching', '/review', query={'session': 'S1'})
        self.assertEqual((2, []), (full['coverage'], full['missing']))
        self.assertEqual('pending_unresolved', self.finish(status=409)['error'])

        # 故意先核 R2（not_applied）再核 R1（applied），笔序仍以实涂顺序固定
        self.assertEqual('not_applied', self.reconcile('R2')['outcome'])
        applied = self.reconcile('R1')
        self.assertEqual(('applied', r1), (applied['outcome'], applied['receipt']))
        # 重办已核回单可查同一结论
        self.assertEqual('applied', self.reconcile('R1')['outcome'])

        book = self.finish()
        self.assertEqual(['R1', 'B1', 'B2'], [stroke['operation'] for stroke in book['strokes']])
        self.assertEqual([1, 2, 1], [stroke['cell'] for stroke in book['strokes']])
        self.assertEqual([('red', None), ('blue', 1), ('blue', 1)],
                         [(stroke['glaze'], stroke['cleaning']) for stroke in book['strokes']])
        self.assertEqual([], book['pending'])
        self.assertEqual(1, book['changeover']['cleaning'])

        # 重开两台沿用原库：旧结论与册内容保持；闭场后首次试涂统一拒办
        self.restart()
        recovered = self.call('teaching', '/book', query={'book': book['book']})
        self.assertEqual(book, recovered)
        self.assertEqual('session_not_open', self.apply('R2', 2, 409, glaze='red')['error'])
        self.assertEqual(r1, self.apply('R1', 1, glaze='red'))
        page = self.call('teaching', '/book', query={'book': book['book']}, page=True)
        self.assertLess(page.index('红釉'), page.index('蓝釉'))
        self.assertIn('清洗任次 1', page)

    def test_changeover_same_op_same_params_reclaims_single_cleaning(self):
        self.prepare(switchable=True)
        first = self.changeover(pending=['R1', 'R2'])
        second = self.changeover(pending=['R2', 'R1'])
        self.assertEqual(first, second)
        self.assertEqual((1, 1, 1), (self.count('cleanings'), self.count('bench_changeovers'),
                                     self.count('changeovers')))
        # 同号改报待核集合 -> 409，现场记录不动
        conflict = self.changeover(pending=['R9'], status=409)
        self.assertEqual('changeover_conflict', conflict['error'])
        self.changeover(operation='C2', status=409)
        self.assertEqual((1, 1, 1), (self.count('cleanings'), self.count('bench_changeovers'),
                                     self.count('changeovers')))

    def test_red_order_applied_before_wash_reconciles_to_original_receipt(self):
        # CHANGEOVER.md 第 4 步：R2 在实洗前实际涂成
        self.prepare(switchable=True)
        r1 = self.apply('R1', 1, glaze='red')
        with self.teaching_wire.lose_response('POST', '/apply', operation='R2') as lost:
            with self.assertRaises(RemoteDisconnected):
                request(self.teaching, '/apply', page=True,
                        fields=self.stroke_fields('R2', 2, glaze='red'))
            self.assertTrue(lost.entered.is_set())
        changeover = self.changeover(pending=['R1', 'R2'])
        # 蓝单仍可先办
        b1 = self.apply('B1', 2, glaze='blue')
        self.assertEqual(changeover['cleaning'], b1['cleaning'])
        r2 = self.call('teaching', '/receipt', query={'session': 'S1', 'operation': 'R2'})
        self.assertEqual('red', r2['glaze'])
        # 核回原红釉实执；最终册按 R1、R2、B1 排列
        self.assertEqual('applied', self.reconcile('R2')['outcome'])
        self.assertEqual('applied', self.reconcile('R1')['outcome'])
        book = self.finish()
        self.assertEqual(['R1', 'R2', 'B1'], [stroke['operation'] for stroke in book['strokes']])
        self.assertEqual([1, 2, 2], [stroke['cell'] for stroke in book['strokes']])
        self.assertEqual([('red', None), ('red', None), ('blue', 1)],
                         [(stroke['glaze'], stroke['cleaning']) for stroke in book['strokes']])

    def test_reconcile_unavailable_keeps_pending_intact(self):
        self.prepare(switchable=True)
        self.apply('R1', 1, glaze='red')
        self.changeover(pending=['R1'])
        with self.bench_wire.fail('/cleaning'):
            error = self.reconcile('R1', status=503)
        self.assertEqual('peer_unavailable', error['error'])
        review = self.call('teaching', '/review', query={'session': 'S1'})
        self.assertEqual(['R1'], review['pending'])
        self.assertEqual('pending_unresolved', self.finish(status=409)['error'])
        # 故障恢复后核回成功
        self.assertEqual('applied', self.reconcile('R1')['outcome'])
        self.assertEqual([], self.call('teaching', '/review', query={'session': 'S1'})['pending'])

    def test_unknown_pending_and_invalid_reconcile(self):
        self.prepare(switchable=True)
        self.changeover(pending=['R1'])
        self.assertEqual('pending_missing', self.reconcile('NOPE', status=404)['error'])
        # 失答登记重复返回 422
        duplicate = self.call('bench', '/changeover', 422, form_body=True, fields={
            'session': 'S1', 'brush': 'P', 'operation': 'C9', 'glaze': 'blue',
            'pending': 'R1,R1'})
        self.assertEqual('invalid_pending', duplicate['error'])

    def test_reconcile_rejected_on_normal_session(self):
        self.prepare(session='S9')
        error = self.reconcile('X', session='S9', status=409)
        self.assertEqual('not_switchable_session', error['error'])

    def test_form_and_json_share_decisions(self):
        self.prepare(switchable=True)
        self.apply('R1', 1, glaze='red')
        form_result = self.call('bench', '/changeover', 200, form_body=True, fields={
            'session': 'S1', 'brush': 'P', 'operation': 'C1', 'glaze': 'blue', 'pending': 'R1'})
        json_result = self.call('bench', '/changeover', 200, fields={
            'session': 'S1', 'brush': 'P', 'operation': 'C1', 'glaze': 'blue', 'pending': ['R1']})
        self.assertEqual(form_result, json_result)
        # 同号异参两种裁决一致且不改记录
        form_conflict = self.call('bench', '/changeover', 409, form_body=True, fields={
            'session': 'S1', 'brush': 'P', 'operation': 'C1', 'glaze': 'blue', 'pending': 'R9'})
        json_conflict = self.call('bench', '/changeover', 409, fields={
            'session': 'S1', 'brush': 'P', 'operation': 'C1', 'glaze': 'blue', 'pending': ['R9']})
        self.assertEqual(form_conflict['error'], json_conflict['error'])
        # 试涂同号异参同样 409，表单与 JSON 裁决一致
        form_conflict = self.call('teaching', '/apply', 409, form_body=True, fields={
            'session': 'S1', 'cell': 2, 'brush': 'P', 'operation': 'R1', 'glaze': 'red'})
        json_conflict = self.call('teaching', '/apply', 409, fields={
            'session': 'S1', 'cell': 2, 'brush': 'P', 'operation': 'R1', 'glaze': 'red'})
        self.assertEqual(form_conflict['error'], json_conflict['error'])
        self.assertEqual(1, self.count('receipts'))

    def test_confirm_failure_retry_completes_without_duplicate_wash(self):
        self.prepare(switchable=True)
        with self.teaching_wire.fail('/changeover-confirm'):
            fault = self.changeover(pending=['R1'], status=503)
        self.assertEqual('injected_fault', fault['error'])
        # 试涂台尚无换色记录，蓝釉仍不可用
        self.assertEqual('glaze_unavailable', self.apply('B1', 1, 409, glaze='blue')['error'])
        # 原操作号重送：备料台复用本地实洗装填，再向试涂台确认
        retry = self.changeover(pending=['R1'])
        self.assertEqual(1, retry['cleaning'])
        blue = self.apply('B1', 1, glaze='blue')
        self.assertEqual(('blue', 1), (blue['glaze'], blue['cleaning']))
        self.assertEqual(['R1'], self.call('teaching', '/review', query={'session': 'S1'})['pending'])
        self.assertEqual((1, 1, 1), (self.count('cleanings'), self.count('bench_changeovers'),
                                     self.count('changeovers')))

    def test_blue_issue_is_current_and_brush_state_after_changeover(self):
        _, red_issue = self.prepare(switchable=True)
        changeover = self.changeover()
        brush = self.call('bench', '/brush', query={'brush': 'P'})
        self.assertEqual(('issued', changeover['blue_issue']), (brush['state'], brush['current_issue']))
        current = self.call('bench', '/issue', query={'issue': changeover['blue_issue']})
        self.assertEqual(('blue', 'S1'), (current['glaze'], current['session']))
        self.call('bench', '/issue', 404, query={'issue': red_issue['issue']})
        cleaning = self.call('bench', '/cleaning', query={'cleaning': changeover['cleaning']})
        self.assertEqual(red_issue['issue'], cleaning['issue'])
        station = self.call('teaching', '/session', query={'session': 'S1'})
        self.assertEqual(changeover['blue_issue'], station['issue'])
