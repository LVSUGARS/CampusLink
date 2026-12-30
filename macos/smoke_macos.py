"""Exercise the unpacked app in an empty home on the macOS build runner."""
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit


def main(bundle):
    with tempfile.TemporaryDirectory() as home:
        link = Path(home) / "Library/Application Support/CampusLink/panel.txt"
        proc = subprocess.Popen([bundle / "Contents/MacOS/CampusLink", "--background"],
                                env={**os.environ, "HOME": home})
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError(f"App exited before startup ({proc.returncode})")
                if link.is_file() and link.stat().st_size:
                    break
                time.sleep(.2)
            url = urlsplit(link.read_text())
            assert url.hostname == "127.0.0.1" and url.fragment
            headers = {"Origin": "http://" + url.netloc, "X-Panel-Key": url.fragment}
            for method, path in [("GET", "/"), ("POST", "/status"), ("POST", "/exit")]:
                conn = http.client.HTTPConnection(url.hostname, url.port, timeout=8)
                conn.request(method, path, headers=headers)
                response = conn.getresponse()
                body = response.read()
                conn.close()
                assert response.status == 200, path
                if path == "/":
                    assert b"CampusLink" in body and b'"platform": "macos"' in body
                elif path == "/status":
                    assert json.loads(body)["update"]["version"] == "1.2.0-beta.2"
                    time.sleep(3)  # Catch delayed errors during menu bar initialization.
            assert proc.wait(timeout=20) == 0
            print("Archived app passed background launch, panel, status and exit checks")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
