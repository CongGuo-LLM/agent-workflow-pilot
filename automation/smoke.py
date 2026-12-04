"""Run the pilot's independently maintained HTTP acceptance checks."""

import argparse
import json
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

from pilot_demo.__main__ import Handler


def smoke(require_health):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = HTTPConnection(*server.server_address, timeout=5)
        try:
            client.request("GET", "/")
            response = client.getresponse()
            if response.status != 200 or response.read(1024) != b"Agent workflow pilot\n":
                raise AssertionError("GET / changed")
            client.request("GET", "/missing")
            response = client.getresponse()
            if response.status != 404:
                raise AssertionError("Unknown routes must return 404")
            response.read()
            if require_health:
                client.request("GET", "/health")
                response = client.getresponse()
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise AssertionError("GET /health must return HTTP 200 with application/json")
                if json.loads(response.read(1024)) != {"status": "ok"}:
                    raise AssertionError('GET /health must return {"status": "ok"}')
        finally:
            client.close()
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-health", action="store_true")
    smoke(parser.parse_args().require_health)
