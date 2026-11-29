from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/ffi-events":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        print(self.rfile.read(length).decode("utf-8"), flush=True)
        self.send_response(204)
        self.end_headers()


HTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
