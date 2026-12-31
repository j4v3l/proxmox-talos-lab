"""Publish only the latest complete KRR report, never the working directory."""
import datetime
import http.server
from pathlib import Path
import subprocess
import sys
import threading
import time

report = Path("/tmp/krr.html")
prometheus = "http://monitoring-kube-prometheus-prometheus.monitoring.svc.cluster.local:9090"


def update():
    while True:
        try:
            temp = report.with_suffix(".next.html")
            temp.unlink(missing_ok=True)
            command = [
                sys.executable, "krr.py", "simple", "--prometheus-url", prometheus,
                "--history-duration", "72", "--timeframe_duration", "5",
                "--max-workers", "2", "--formatter", "html", "--fileoutput", str(temp),
                "--resource", "Deployment", "--resource", "StatefulSet",
                "--resource", "DaemonSet", "--resource", "Job", "--resource", "CronJob",
            ]
            subprocess.run(command, check=True, timeout=1500, stdout=subprocess.DEVNULL)
            if not temp.is_file() or b"<html" not in temp.read_bytes() or temp.stat().st_size < 2000:
                raise ValueError("KRR did not produce a complete HTML report")
            temp.replace(report)
            print("KRR report published", flush=True)
            time.sleep(21600)
        except Exception as error:
            print("Report failed", type(error).__name__, str(error)[:300], flush=True)
            time.sleep(300)


class Report(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path not in ["/", "/health"]:
            return self.send_error(404)
        if not report.exists() or time.time() - report.stat().st_mtime > 9 * 3600:
            return self.send_error(503, "Awaiting a fresh KRR report")
        stamp = datetime.datetime.fromtimestamp(report.stat().st_mtime, datetime.timezone.utc)
        banner = ("<h2>Talos Lab &middot; KRR</h2><p>Read-only recommendations &middot; "
                  f"{stamp:%Y-%m-%d %H:%M UTC} &middot; up to 72 hours of metrics</p>")
        body = b"ok" if self.path == "/health" else report.read_bytes().replace(
            b"<body>", b"<body>" + banner.encode(), 1)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)


threading.Thread(target=update, daemon=True).start()
http.server.ThreadingHTTPServer(("0.0.0.0", 8080), Report).serve_forever()
