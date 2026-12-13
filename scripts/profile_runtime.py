"""Opt-in Gunicorn ASGI wrapper for a disposable profiling container."""

import asyncio
import cProfile
import gc
import json
import os
import signal
import tracemalloc
from collections import deque
from pathlib import Path

from starlette.types import Message, Receive, Scope, Send

from main import app as api


class RuntimeProfile:
    def __init__(self) -> None:
        self.mode = os.environ["PROFILE_MODE"]
        self.output = Path(os.environ.get("PROFILE_OUTPUT", "/profiles"))
        self.samples: deque[float] = deque(maxlen=12_000)
        self.profiler = cProfile.Profile()
        self.snapshot: tracemalloc.Snapshot | None = None
        self.window = 0

    async def sample_loop(self) -> None:
        timer = asyncio.get_running_loop().time
        while True:
            expected = timer() + 0.010
            await asyncio.sleep(0.010)
            self.samples.append(max(0.0, timer() - expected) * 1000)

    def checkpoint(self) -> None:
        self.window += 1
        prefix = self.output / f"{self.mode}-{os.getpid()}-{self.window}"
        if self.mode == "cpu":
            if self.window == 1:
                self.profiler.enable()
            else:
                self.profiler.disable()
                self.profiler.dump_stats(str(prefix.with_suffix(".prof")))
        if self.mode == "memory":
            gc.collect()
            current, peak = tracemalloc.get_traced_memory()
            snapshot = tracemalloc.take_snapshot()
            differences = []
            if self.snapshot is not None:
                differences = [
                    {
                        "location": str(stat.traceback),
                        "bytes": stat.size_diff,
                        "blocks": stat.count_diff,
                    }
                    for stat in snapshot.compare_to(self.snapshot, "lineno")[:25]
                ]
            self.snapshot = snapshot
            tracemalloc.reset_peak()
            memory = {
                "current_bytes": current,
                "peak_bytes": peak,
                "differences": differences,
            }
            prefix.with_suffix(".json").write_text(json.dumps(memory))
        if self.mode == "lag":
            prefix.with_suffix(".json").write_text(json.dumps(list(self.samples)))
        self.samples.clear()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "lifespan":
            await api(scope, receive, send)
            return
        loop = asyncio.get_running_loop()
        sampler: asyncio.Task[None] | None = None

        async def profiling_startup(message: Message) -> None:
            nonlocal sampler
            if message["type"] == "lifespan.startup.complete":
                if self.mode == "memory":
                    tracemalloc.start(1)
                if self.mode == "lag":
                    sampler = asyncio.create_task(self.sample_loop())
                    if os.environ.get("PROFILE_ASYNCIO_DEBUG") == "1":
                        loop.set_debug(True)
                        loop.slow_callback_duration = 0.020
                loop.add_signal_handler(signal.SIGURG, self.checkpoint)
            await send(message)

        try:
            await api(scope, receive, profiling_startup)
        finally:
            loop.remove_signal_handler(signal.SIGURG)
            if sampler is not None:
                sampler.cancel()


app = RuntimeProfile()
