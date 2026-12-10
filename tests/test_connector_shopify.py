import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from know_your_rival.cli import main

CONNECTOR = Path(__file__).parent.parent / "connectors" / "shopify" / "fetch_orders.py"
PAYLOAD = json.loads((Path(__file__).parent / "fixtures" / "shopify_orders_api_synthetic.json").read_text())
TOKEN = "shpat_synthetic_test_token_not_real"


def load_connector():
    spec = importlib.util.spec_from_file_location("fetch_orders", CONNECTOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_store(port_holder, *, status_for_bad_token=401):
    """A local stand-in for the store: two pages linked by a Link header, token checked on every request."""

    class Handler(BaseHTTPRequestHandler):
        seen_tokens: list[str] = []

        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self):  # noqa: N802
            token = self.headers.get("X-Shopify-Access-Token", "")
            Handler.seen_tokens.append(token)
            if token != TOKEN:
                self.send_response(status_for_bad_token)
                self.end_headers()
                return
            port = port_holder["port"]
            if "page_info=page2" in self.path:
                body = {"orders": PAYLOAD["orders"][2:]}
                self.send_response(200)
            else:
                body = {"orders": PAYLOAD["orders"][:2]}
                self.send_response(200)
                self.send_header(
                    "Link", f'<http://127.0.0.1:{port}/admin/api/2026-10/orders.json?page_info=page2>; rel="next"'
                )
            data = json.dumps(body).encode()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port_holder["port"] = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, Handler


@pytest.fixture
def store():
    holder: dict = {}
    server, handler = fake_store(holder)
    yield holder["port"], handler
    server.shutdown()
    server.server_close()


def test_connector_follows_pagination_and_writes_raw_pages(tmp_path, monkeypatch, store):
    port, handler = store
    monkeypatch.setenv("KYR_SHOPIFY_SHOP", "example-store.myshopify.com")
    monkeypatch.setenv("KYR_SHOPIFY_TOKEN", TOKEN)
    connector = load_connector()
    monkeypatch.setattr(connector, "PAGE_DELAY_SECONDS", 0)
    out = tmp_path / "raw"
    code = connector.run(
        [
            "--since",
            "2026-03-01T00:00:00-05:00",
            "--out-dir",
            str(out),
            "--base-url",
            f"http://127.0.0.1:{port}",
        ]
    )
    assert code == 0
    combined = json.loads((out / "orders.json").read_text(encoding="utf-8"))
    assert [o["name"] for o in combined] == ["#1001", "#1002", "#1003"]
    assert (out / "orders_page_001.json").exists() and (out / "orders_page_002.json").exists()


def test_token_never_lands_in_files(tmp_path, monkeypatch, store, capsys):
    port, _ = store
    monkeypatch.setenv("KYR_SHOPIFY_SHOP", "example-store.myshopify.com")
    monkeypatch.setenv("KYR_SHOPIFY_TOKEN", TOKEN)
    connector = load_connector()
    monkeypatch.setattr(connector, "PAGE_DELAY_SECONDS", 0)
    out = tmp_path / "raw"
    connector.run(
        ["--since", "2026-03-01T00:00:00-05:00", "--out-dir", str(out), "--base-url", f"http://127.0.0.1:{port}"]
    )
    for file in out.iterdir():
        assert TOKEN not in file.read_text(encoding="utf-8")
    assert TOKEN not in capsys.readouterr().out


def test_bad_token_stops_without_retry(tmp_path, monkeypatch, store, capsys):
    port, handler = store
    monkeypatch.setenv("KYR_SHOPIFY_SHOP", "example-store.myshopify.com")
    monkeypatch.setenv("KYR_SHOPIFY_TOKEN", "wrong")
    connector = load_connector()
    code = connector.run(
        [
            "--since",
            "2026-03-01T00:00:00-05:00",
            "--out-dir",
            str(tmp_path / "raw"),
            "--base-url",
            f"http://127.0.0.1:{port}",
        ]
    )
    assert code == 1
    assert "stopped" in capsys.readouterr().err
    assert len(handler.seen_tokens) == 1  # no retry around the refusal


def test_missing_environment_is_a_usage_error(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("KYR_SHOPIFY_TOKEN", raising=False)
    monkeypatch.delenv("KYR_SHOPIFY_SHOP", raising=False)
    connector = load_connector()
    assert connector.run(["--since", "2026-03-01T00:00:00-05:00", "--out-dir", str(tmp_path)]) == 2


def test_import_command_converts_connector_output(tmp_path):
    out = tmp_path / "orders.csv"
    code = main(
        [
            "import",
            "shopify-json",
            "--json",
            str(Path(__file__).parent / "fixtures" / "shopify_orders_api_synthetic.json"),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    assert out.read_text(encoding="utf-8").splitlines()[0].startswith("Name,")
