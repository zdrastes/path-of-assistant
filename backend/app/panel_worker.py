"""One in-flight panel analysis and one replaceable frame. No UI or hotkey dependencies."""
import threading
import time
import uuid

from app import hot_priority


class LatestFrame:
    def __init__(self, stop, channel, read=None):
        self.stop, self.channel, self.read = stop, channel, read
        self.condition = threading.Condition()
        self.pending = self.current = None
        self.stream = ""
        self.thread = threading.Thread(target=self.run, name="panel-reader", daemon=True)
        self.thread.start()

    def offer(self, window, target, label, epoch, probe):
        context = self.channel() if target and label in ("merchant","stash") and not self.stop.is_set() else None
        key = (target,label,epoch,context["scope"]) if context else None
        if key != self.current:
            self.stream = uuid.uuid4().hex
            self.current = key
            with self.condition:
                self.pending = None
        if not key or self.stop.is_set() or hot_priority.foreground_busy():
            return
        if probe._epoch!=epoch:
            return
        frame = window.capture(target, panel=True)
        if frame is None:
            return
        stream = self.stream

        def valid():
            return (not self.stop.is_set() and stream==self.stream and epoch==probe._epoch
                    and window.target()==target and probe.status()==label)

        with self.condition:
            self.pending = (context, frame, stream, label, valid)
            self.condition.notify()

    def run(self):
        while not self.stop.is_set():
            with self.condition:
                self.condition.wait_for(lambda: self.pending or self.stop.is_set(), timeout=1)
                job, self.pending = self.pending, None
            if job:
                try:
                    self.process(*job)
                except Exception:
                    # Optional analysis may fail without disabling title detection or hotkeys.
                    self.stop.wait(2)
                finally:
                    job = None

    def process(self, context, frame, stream, label, valid):
        if not valid() or hot_priority.foreground_busy():
            return
        start = time.monotonic()
        if not self.read:
            from app.panel_reader import read_panel
            self.read = read_panel
        result = self.read(frame,label)
        elapsed = round(1000*(time.monotonic()-start))
        if not result or elapsed>8000 or not valid():
            return
        fields = {k:result[k] for k in ("layout","balances","grid","items","rejected") if k in result}
        self.channel(dict(**context, **fields, action=label, stream=stream, elapsed=elapsed))
