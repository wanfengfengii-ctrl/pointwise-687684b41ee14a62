from argparse import ArgumentParser
from contextlib import ExitStack
from pathlib import Path
from threading import Thread

from application.server import build_teaching_server
from bench.server import build_bench_server
from demo import origin, stop_server


def main(argv=None):
    parser = ArgumentParser(description="启动陶艺工坊的两台工作站")
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--state-dir", type=Path, default=Path.cwd())
    options = parser.parse_args(argv)

    with ExitStack() as stack:
        teaching = stack.enter_context(build_teaching_server(options.state_dir / "teaching.sqlite3", options.port))
        bench = stack.enter_context(build_bench_server(options.state_dir / "bench.sqlite3", 0, origin(teaching)))
        teaching.peer = origin(bench)
        worker = Thread(target=bench.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        worker.start()
        stack.callback(stop_server, bench, worker)
        try:
            teaching.serve_forever(poll_interval=0.05)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
