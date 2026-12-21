import http.client
import threading

import pytest

server = pytest.importorskip("server")


@pytest.fixture()
def running_server():
    import socketserver

    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), server.ProxyHTTPRequestHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def request(port, path, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("POST", path, body=b'{"messages":[]}', headers=headers or {})
    response = conn.getresponse()
    response.read()
    return response.status


def test_proxy_refuses_cross_site_requests(running_server):
    url = "/proxy?url=http%3A%2F%2F127.0.0.1%3A9379%2Fv1%2Fchat%2Fcompletions"
    assert request(running_server, url, {"Sec-Fetch-Site": "cross-site"}) == 403


def test_proxy_refuses_non_local_clients(monkeypatch, running_server):
    monkeypatch.setattr(server, "is_local_client", lambda address: False)
    url = "/proxy?url=http%3A%2F%2F127.0.0.1%3A9379%2Fv1%2Fchat%2Fcompletions"
    assert request(running_server, url) == 403
