from contextlib import ExitStack
from tempfile import TemporaryDirectory
from unittest import TestCase

from application.server import TeachingRequestHandler
from application.store import teaching_transaction
from bench.server import BenchRequestHandler
from bench.store import bench_transaction
from demo import request, running_workshop
from tests.wire import WireControl
from workshop_data import read_sample


class WorkshopTest(TestCase):
    def setUp(self):
        self.sample = read_sample()
        self.resources = ExitStack()
        self.addCleanup(self.resources.close)
        self.root = self.resources.enter_context(TemporaryDirectory(prefix='pottery-regression-'))
        self.teaching_wire = WireControl()
        self.bench_wire = WireControl()
        self.boot()

    def boot(self):
        self.runtime = self.resources.enter_context(ExitStack())
        self.teaching, self.bench = self.runtime.enter_context(running_workshop(
            self.root, teaching_handler=self.teaching_wire.handler(TeachingRequestHandler),
            bench_handler=self.bench_wire.handler(BenchRequestHandler)))

    def restart(self):
        self.runtime.close()
        self.boot()

    def call(self, station, route, status=200, **parameters):
        actual, payload = request(getattr(self, station), route, **parameters)
        self.assertEqual(status, actual, payload)
        return payload

    def release(self, targets=None, glaze=None, revision=None):
        job = self.sample['class']
        return self.call('teaching', '/release', 201, form_body=True, fields={
            'revision': revision or self.sample['panel']['revision'], 'glaze': glaze or job['glaze'],
            'targets': ','.join(map(str, job['targets'] if targets is None else targets))})

    def register(self, session='S1'):
        return self.call('teaching', '/session', 201, fields={'session': session, 'desk': self.sample['class']['desk']})

    def load(self, session='S1', glaze='red'):
        return self.call('bench', '/load', 201, form_body=True, fields={'session': session, 'brush': 'P', 'glaze': glaze})

    def open_fields(self, release, issue, session='S1'):
        return {'session': session, 'release': release['release'], 'issue': issue['issue']}

    def prepare(self, session='S1', *, targets=None, glaze='red', switchable=False):
        release = self.release(targets=targets, glaze=glaze)
        self.register(session)
        issue = self.load(session, glaze)
        self.call('teaching', '/open', form_body=True,
                  fields={**self.open_fields(release, issue, session),
                          **({'switchable': '1'} if switchable else {})})
        return release, issue

    def changeover(self, operation='C1', *, session='S1', brush='P', pending=None, status=200):
        return self.call('bench', '/changeover', status, form_body=True,
                         fields={'session': session, 'brush': brush, 'operation': operation, 'glaze': 'blue',
                                 'pending': ','.join(pending or [])})

    def reconcile(self, operation, *, session='S1', status=200):
        return self.call('teaching', '/reconcile', status, form_body=True,
                         fields={'session': session, 'operation': operation})

    def stroke_fields(self, operation, cell, *, session='S1', brush='P', glaze=None):
        fields = {'session': session, 'operation': operation, 'cell': cell, 'brush': brush}
        if glaze is not None:
            fields['glaze'] = glaze
        return fields

    def apply(self, operation, cell, status=200, *, session='S1', brush='P', page=False, glaze=None):
        return self.call('teaching', '/apply', status,
                         fields=self.stroke_fields(operation, cell, session=session, brush=brush, glaze=glaze),
                         page=page, form_body=True)

    def finish(self, session='S1', status=201):
        return self.call('teaching', '/finish', status, form_body=True,
                         fields={'session': session, 'notes': self.sample['class']['notes']})

    def clean(self, session='S1', status=201, *, page=False):
        return self.call('bench', '/clean', status, fields={'session': session, 'brush': 'P'}, page=page, form_body=True)

    def count(self, table):
        # Only these fixed statements run against the isolated test databases.
        teaching = {'releases': 'SELECT count(*) FROM releases', 'books': 'SELECT count(*) FROM books',
                    'receipts': 'SELECT count(*) FROM receipts', 'changeovers': 'SELECT count(*) FROM changeovers',
                    'pending_orders': 'SELECT count(*) FROM pending_orders'}
        bench = {'fills': 'SELECT count(*) FROM fills', 'issues': 'SELECT count(*) FROM issues',
                 'cleanings': 'SELECT count(*) FROM cleanings',
                 'bench_changeovers': 'SELECT count(*) FROM bench_changeovers'}
        if table in teaching:
            from pathlib import Path
            with teaching_transaction(Path(self.root) / 'teaching.sqlite3', write=False) as db:
                return db.execute(teaching[table]).fetchone()[0]
        from pathlib import Path
        with bench_transaction(Path(self.root) / 'bench.sqlite3', write=False) as db:
            return db.execute(bench[table]).fetchone()[0]
