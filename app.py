"""
本地演示服务器。

运行方式：
python app.py

然后访问：
http://127.0.0.1:8000
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from midi_exporter import (
    DEFAULT_BPM,
    DEFAULT_VOLUME,
    export_arrangement_to_bytes,
)


BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"
HOST = "127.0.0.1"
PORT = 8000


class MidiDemoHandler(BaseHTTPRequestHandler):
    """
    提供一个最小可用的本地 Web 界面。
    """

    def do_GET(self):
        if self.path in {"/", "/index.html"}:
            self._serve_index()
            return

        self.send_error(404, "Not Found")

    def do_POST(self):
        if self.path == "/api/export":
            self._handle_export()
            return

        self.send_error(404, "Not Found")

    def _serve_index(self):
        html = INDEX_FILE.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def _handle_export(self):
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length)
            payload = json.loads(raw_body.decode("utf-8"))

            melody_score = payload["melody_score"]
            chord_progression = payload["chord_progression"]
            bpm = int(payload.get("bpm", DEFAULT_BPM))
            melody_volume = int(payload.get("melody_volume", DEFAULT_VOLUME))
            chord_volume = int(payload.get("chord_volume", 80))
            output_name = payload.get("output_name", "web_arranger.mid")

            midi_bytes = export_arrangement_to_bytes(
                melody_score=melody_score,
                chord_progression=chord_progression,
                bpm=bpm,
                melody_volume=melody_volume,
                chord_volume=chord_volume,
            )

            safe_name = Path(output_name).name or "web_arranger.mid"
            self.send_response(200)
            self.send_header("Content-Type", "audio/midi")
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
            self.send_header("Content-Length", str(len(midi_bytes)))
            self.end_headers()
            self.wfile.write(midi_bytes)
        except Exception as exc:
            error_body = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
            self.send_response(400)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(error_body)))
            self.end_headers()
            self.wfile.write(error_body)

    def log_message(self, format, *args):
        """
        简化终端输出，保留必要的访问日志。
        """
        print(f"[HTTP] {self.address_string()} - {format % args}")


def main():
    server = ThreadingHTTPServer((HOST, PORT), MidiDemoHandler)
    print(f"本地演示页已启动：http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
