"""Start the local API and Streamlit console together."""

import os
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen


def main() -> None:
    environment = os.environ.copy()
    environment.setdefault("API_URL", "http://127.0.0.1:8000")
    api = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "skyline.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ],
        env=environment,
    )
    ui: subprocess.Popen[bytes] | None = None
    try:
        for _ in range(360):
            if api.poll() is not None:
                raise SystemExit("The API stopped. Check the messages above for details.")
            try:
                with urlopen("http://127.0.0.1:8000/health", timeout=1):
                    break
            except (URLError, TimeoutError):
                time.sleep(0.5)
        else:
            raise SystemExit("The API did not start in time.")
        ui = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                "src/skyline/dashboard.py",
                "--server.address",
                "127.0.0.1",
                "--server.port",
                "8501",
            ],
            env=environment,
        )
        ui.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for process in (ui, api):
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait()


if __name__ == "__main__":
    main()
