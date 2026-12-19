"""Watch for a local report with a real timer. No API key or network required.

After installing the checkout, run `python examples/heartbeat_scheduler.py`.
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from memory_remains import HeartbeatRun, HostKit, SessionState


def main() -> None:
    with TemporaryDirectory() as folder:
        root = Path(folder)
        report = root / "report.txt"
        checked, notified = Event(), Event()

        def check(run: HeartbeatRun) -> str:
            if report.exists():
                return report.read_text(encoding="utf-8")
            checked.set()
            return "NO_REPLY"

        def notify(text: str) -> None:
            print(text)
            notified.set()

        kit = HostKit.open(root)
        session = SessionState.new(
            session_key="agent:main:heartbeat", session_id="report-demo", kind="heartbeat"
        )
        scheduler = kit.heartbeat_scheduler(session, reply=check, send=notify)
        scheduler.schedule("report", "Tell me when the report is ready.", every="1s")
        with scheduler:
            if not checked.wait(timeout=10):
                raise TimeoutError("The first check did not run.")
            # The first check was quiet. Make the report available for the next one.
            report.write_text("Your weekly report is ready.", encoding="utf-8")
            if not notified.wait(timeout=10):
                raise TimeoutError("The report notification did not arrive.")


if __name__ == "__main__":
    main()
