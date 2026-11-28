from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event, Lock

from workshop_data import Problem


@dataclass
class Gate:
    method: str
    route: str
    fields: dict
    entered: Event = field(default_factory=Event)
    proceed: Event = field(default_factory=Event)

    def matches(self, method, route, fields):
        return self.method == method and self.route == route and all(fields.get(k) == v for k, v in self.fields.items())


class WireControl:
    def __init__(self):
        self.lock = Lock()
        self.holds = []
        self.drops = []
        self.faults = set()

    @contextmanager
    def armed(self, queue, gate):
        with self.lock:
            queue.append(gate)
        try:
            yield gate
        finally:
            gate.proceed.set()
            with self.lock:
                if gate in queue:
                    queue.remove(gate)

    def hold(self, method, route, **fields):
        return self.armed(self.holds, Gate(method, route, fields))

    def lose_response(self, method, route, **fields):
        return self.armed(self.drops, Gate(method, route, fields))

    def claim(self, queue, method, route, fields):
        with self.lock:
            for index, gate in enumerate(queue):
                if gate.matches(method, route, fields):
                    return queue.pop(index)
        return None

    @contextmanager
    def fail(self, route, code=503, error='injected_fault'):
        token = (route, code, error)
        with self.lock:
            self.faults.add(token)
        try:
            yield token
        finally:
            with self.lock:
                self.faults.discard(token)

    def handler(self, parent):
        control = self

        class Controlled(parent):
            def dispatch(self, method, route, fields):
                self.wire_action = (method, route, fields)
                with control.lock:
                    fault = next((item for item in control.faults if item[0] == route), None)
                if fault is not None:
                    raise Problem(fault[1], fault[2], '测试夹具注入的对台故障')
                gate = control.claim(control.holds, *self.wire_action)
                if gate is not None:
                    gate.entered.set()
                    if not gate.proceed.wait(8):
                        raise Problem(503, 'test_hold_timeout', '测试夹具未释放请求')
                return super().dispatch(method, route, fields)

            def reply(self, status, result, body):
                if 200 <= status < 300 and hasattr(self, 'wire_action'):
                    gate = control.claim(control.drops, *self.wire_action)
                    if gate is not None:
                        self.close_connection = True
                        gate.entered.set()
                        return
                super().reply(status, result, body)

        return Controlled
