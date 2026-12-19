"""The webhook listener. It checks the delivery, records it, queues work and answers; it never does the work.

Until the signature is checked the sender is unknown, so everything the listener takes from a sender has a limit
of its own: bytes of headers, bytes of body, seconds for the whole request, and connections served at once.
"""

import ipaddress
import json
import logging
import re
import socket
import socketserver
import threading
import time
from collections.abc import Callable
from http import HTTPStatus

from . import relay, webhook
from .config import Config
from .states import DeliveryOutcome, Health
from .store import Store

log = logging.getLogger(__name__)
# Only this address is bound. The public address, when there is one, is a proxy in front of it.
HOST = "127.0.0.1"
# GitHub caps a payload at 25 MB, but the events handled here are far smaller. GitHub's example pull_request payload
# is 28 KB, and its one field of free length is the pull request's text, at most 65,536 characters, which is 0.8 MB
# when every character is written as two \uXXXX escapes. An installation payload is 3 KB plus about 140 bytes per
# repo, so 1 MB holds about 7,000 repos.
MAX_BODY_BYTES = 1024 * 1024
# A delivery from GitHub has under 1 KB of headers, and a proxy adds a few lines.
MAX_HEADER_BYTES = 8 * 1024
# From accepting the connection to the last byte of the body. GitHub gives up on a delivery after 10 seconds itself.
REQUEST_DEADLINE_SECONDS = 10
# How long the answer may take to send, and how long the sender then has to close its side.
CLOSE_WAIT_SECONDS = 1
# Requests served at once. Each holds at most MAX_HEADER_BYTES + MAX_BODY_BYTES and is answered in milliseconds
# once its body is here, so this covers a burst from GitHub and bounds the memory at about 32 MB.
MAX_CONNECTIONS = 32
METHOD_OF_PATH = {"/healthz": "GET", "/webhook": "POST"}
# A replayed body is not 2xx, so that GitHub's list of deliveries shows it as failed if GitHub ever sent one.
STATUS_OF_OUTCOME = {DeliveryOutcome.ACCEPTED: 202, DeliveryOutcome.REPLAYED_BODY: 409}
RECEIVE_BYTES = 64 * 1024
# GitHub's documented example is 72d3162e-cc78-11e3-81ab-4c9367dc0958.
DELIVERY_ID_FORM = re.compile("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# Every event GitHub sends, and so every event handled in webhook.py, is lowercase words joined by underscores.
# The longest, branch_protection_configuration, has 31 characters.
EVENT_FORM = re.compile("[a-z][a-z_]{0,39}")


class Refused(Exception):
    """The request is answered with this status and nothing more is read from the sender."""

    def __init__(self, status: int, error: str):
        super().__init__(error)
        self.status, self.error = status, error


def _receive(connection: socket.socket, deadline: float) -> bytes:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise Refused(408, f"the request was not complete after {REQUEST_DEADLINE_SECONDS} seconds")
    connection.settimeout(remaining)
    try:
        return connection.recv(RECEIVE_BYTES)
    except TimeoutError:
        raise Refused(408, f"the request was not complete after {REQUEST_DEADLINE_SECONDS} seconds") from None


def _read_head(connection: socket.socket, deadline: float) -> tuple[bytes, bytes]:
    """The request line and headers, and whatever part of the body arrived with them."""
    received = b""
    while b"\r\n\r\n" not in received:
        if len(received) > MAX_HEADER_BYTES:
            raise Refused(431, f"the headers are longer than {MAX_HEADER_BYTES} bytes")
        chunk = _receive(connection, deadline)
        if not chunk:
            raise ConnectionError("the sender closed before the end of the headers")
        received += chunk
    head, _, body_start = received.partition(b"\r\n\r\n")
    if len(head) > MAX_HEADER_BYTES:
        raise Refused(431, f"the headers are longer than {MAX_HEADER_BYTES} bytes")
    return head, body_start


def _parse_head(head: bytes) -> tuple[str, str, dict[str, str]]:
    request_line, *header_lines = head.decode("latin-1").split("\r\n")
    parts = request_line.split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
        raise Refused(400, "not an HTTP/1 request")
    headers: dict[str, str] = {}
    for line in header_lines:
        name, colon, value = line.partition(":")
        if not colon or not name or name != name.strip():
            raise Refused(400, "malformed header")
        name = name.lower()
        if name == "content-length" and name in headers:
            raise Refused(400, "Content-Length is given twice")
        headers[name] = value.strip()
    return parts[0], parts[1], headers


def _shown_sender(peer: str, headers: dict[str, str]) -> str:
    """The sender as the log shows it. For display only: no decision may read it, because anyone can send the header.

    Behind Tailscale Funnel every request comes from 127.0.0.1, and Funnel sets X-Forwarded-For to the address it was
    reached from, replacing any value the sender gave.
    """
    forwarded = headers.get("x-forwarded-for")
    if forwarded is None:
        return peer
    try:
        addresses = [ipaddress.ip_address(part.strip()) for part in forwarded.split(",")]
    except ValueError:
        addresses = []
    # ipaddress takes any text after the % of an IPv6 address as its scope id and prints it back, even in
    # `compressed`, and an address on the internet has none.
    if not addresses or any(getattr(address, "scope_id", None) for address in addresses):
        return f"{peer} (its X-Forwarded-For is not a list of addresses)"
    return f"{', '.join(map(str, addresses))} via {peer}"


def _shown_delivery_id(delivery_id: str) -> str:
    """The delivery id as the log shows it: as sent only in GitHub's documented form, a lowercase GUID.

    The signature does not cover the header, so a sender can put a line break or 8 KB of text in it.
    """
    return delivery_id if DELIVERY_ID_FORM.fullmatch(delivery_id) else "<not a GitHub delivery id>"


def _shown_event(event: str) -> str:
    """The event header as the log shows it: as sent only when it has the form of GitHub's event names."""
    return event if EVENT_FORM.fullmatch(event) else "<not a GitHub event name>"


def _event_name(event: str, payload: dict) -> str:
    """`pull_request.opened`, or the event alone when the delivery has no action, as a ping has none."""
    action = payload.get("action")
    return f"{_shown_event(event)}.{action}" if action else _shown_event(event)


def _body_length(headers: dict[str, str]) -> int:
    """Raises before a byte of the body is read when the sender does not say its length or says too much."""
    digits = headers.get("content-length", "")
    if "transfer-encoding" in headers or not re.fullmatch("[0-9]+", digits):
        raise Refused(411, "Content-Length is required")
    digits = digits.lstrip("0") or "0"
    if len(digits) > len(str(MAX_BODY_BYTES)) or int(digits) > MAX_BODY_BYTES:
        raise Refused(413, f"the payload is larger than {MAX_BODY_BYTES} bytes")
    return int(digits)


def _read_body(connection: socket.socket, deadline: float, length: int, body_start: bytes) -> bytes:
    """Exactly `length` bytes. Bytes a sender adds beyond its stated length are never kept."""
    body = bytearray(body_start[:length])
    while len(body) < length:
        chunk = _receive(connection, deadline)
        if not chunk:
            raise Refused(400, "the body is shorter than Content-Length")
        body += chunk[: length - len(body)]
    return bytes(body)


def _send_and_close(connection: socket.socket, status: int, body: dict) -> None:
    data = json.dumps(body).encode()
    head = (f"HTTP/1.1 {status} {HTTPStatus(status).phrase}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n")
    close_by = time.monotonic() + CLOSE_WAIT_SECONDS
    connection.settimeout(CLOSE_WAIT_SECONDS)
    connection.sendall(head.encode() + data)
    connection.shutdown(socket.SHUT_WR)
    # Closing while request bytes are unread resets the connection, and the sender can then lose the answer.
    # So the rest is read and dropped until the sender closes its side.
    try:
        while (remaining := close_by - time.monotonic()) > 0:
            connection.settimeout(remaining)
            if not connection.recv(RECEIVE_BYTES):
                break
    except TimeoutError:
        pass


class Listener(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = MAX_CONNECTIONS

    def __init__(self, address: tuple[str, int], handler: type[socketserver.BaseRequestHandler]):
        super().__init__(address, handler)
        self._free_handlers = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def process_request(self, request, client_address) -> None:
        # With every handler busy this blocks the accept loop, so further connections wait in the kernel's queue
        # of request_queue_size and are served in order. Each handler ends by its deadline, so the wait is bounded.
        self._free_handlers.acquire()
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._free_handlers.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._free_handlers.release()


def make_server(config: Config, store: Store, workers_alive: Callable[[], int]) -> Listener:
    class Handler(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            deadline = time.monotonic() + REQUEST_DEADLINE_SECONDS
            # The peer until the headers are read, then the forwarded address beside it. For the log only.
            self.sender = self.client_address[0]
            try:
                try:
                    status, reply = self._answer(deadline)
                except Refused as refused:
                    log.warning("request from %s refused with %s: %s", self.sender, refused.status, refused.error)
                    status, reply = refused.status, {"error": refused.error}
                except OSError:
                    raise
                except Exception:
                    log.exception("request from %s failed", self.sender)
                    status, reply = 500, {"error": "internal error"}
                _send_and_close(self.request, status, reply)
            except OSError as e:
                log.debug("connection from %s ended early: %r", self.sender, e)

        def _answer(self, deadline: float) -> tuple[int, dict]:
            head, body_start = _read_head(self.request, deadline)
            method, path, headers = _parse_head(head)
            self.sender = _shown_sender(self.client_address[0], headers)
            if path == relay.ROUTE_PREFIX or path.startswith(relay.ROUTE_PREFIX + "/"):
                body = _read_body(self.request, deadline, _body_length(headers), body_start) if method == "POST" else b""
                return relay.answer(config, store, method, path, headers.get("authorization", ""), body)
            if path not in METHOD_OF_PATH:
                raise Refused(404, "not found")
            if method != METHOD_OF_PATH[path]:
                raise Refused(405, f"{path} takes {METHOD_OF_PATH[path]} only")
            if path == "/healthz":
                alive = workers_alive()
                health = Health.OK if alive == config.workers else Health.WORKERS_STOPPED
                return (200 if health is Health.OK else 503), {"status": health, "workers_alive": alive, "workers": config.workers}
            signature = headers.get("x-hub-signature-256")
            if signature is None:
                raise Refused(401, "bad signature")
            delivery_id, event = headers.get("x-github-delivery"), headers.get("x-github-event")
            if not delivery_id or not event:
                raise Refused(400, "X-GitHub-Delivery and X-GitHub-Event are required")
            length = _body_length(headers)
            if headers.get("expect", "").lower() == "100-continue":
                self.request.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
            body = _read_body(self.request, deadline, length, body_start)
            if not webhook.signature_valid(config.webhook_secret, body, signature):
                raise Refused(401, "bad signature")
            try:
                payload = relay.load_json(body)
                outcome = webhook.receive(store, config.mine_days, config.app_id, delivery_id, event, body, payload)
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                # The type name alone: the repr of a UnicodeDecodeError holds the whole body.
                log.warning("delivery %s (%s) does not have the documented shape: %s",
                            _shown_delivery_id(delivery_id), _shown_event(event), type(e).__name__)
                return 400, {"error": "payload does not have the documented shape"}
            log.info("delivery %s %s from %s: %s",
                     _shown_delivery_id(delivery_id), _event_name(event, payload), self.sender, outcome)
            return STATUS_OF_OUTCOME.get(outcome, 200), {"result": outcome}

    return Listener((HOST, config.port), Handler)
