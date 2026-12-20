"""The demo gateway over mutual TLS on localhost, with certificates made for the run, for evals.calls --bank http."""
from __future__ import annotations

import socket
import subprocess
import ssl
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

from bank.gateway_demo import create_gateway
from bank.http import HttpBank
from bank.mock import MockBank


def openssl(*args, cwd):
    subprocess.run(["openssl", *args], cwd=cwd, check=True, capture_output=True)


def authority(folder, name):
    # Python 3.13 checks certificates strictly: a CA needs these extensions, and so will the bank's.
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", f"/CN={name}",
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-keyout", f"{name}-key.pem", "-out", f"{name}.pem", cwd=folder)


def issue(folder, ca, name, san=""):
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={name}", "-keyout", f"{name}-key.pem",
            "-out", f"{name}.csr", cwd=folder)
    use = "serverAuth" if san else "clientAuth"
    (folder / f"{name}.ext").write_text("basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                                        f"extendedKeyUsage={use}\nauthorityKeyIdentifier=keyid,issuer\n"
                                        + (f"subjectAltName={san}\n" if san else ""))
    openssl("x509", "-req", "-in", f"{name}.csr", "-CA", f"{ca}.pem", "-CAkey", f"{ca}-key.pem", "-CAcreateserial",
            "-days", "1", "-out", f"{name}.pem", "-extfile", f"{name}.ext", cwd=folder)


class TlsGateway:
    def __init__(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="gateway-"))
        authority(self.folder, "bank-ca")
        issue(self.folder, "bank-ca", "gateway", "DNS:localhost,IP:127.0.0.1")
        issue(self.folder, "bank-ca", "agent")
        self._app = create_gateway(MockBank())
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        f = self.folder
        self._server = uvicorn.Server(uvicorn.Config(self._asgi, host="127.0.0.1", port=self.port, log_level="error",
                                                     interface="asgi3", ssl_certfile=str(f / "gateway.pem"),
                                                     ssl_keyfile=str(f / "gateway-key.pem"),
                                                     ssl_ca_certs=str(f / "bank-ca.pem"), ssl_cert_reqs=ssl.CERT_REQUIRED))
        threading.Thread(target=self._server.run, daemon=True).start()
        while not self._server.started:
            time.sleep(0.02)

    async def _asgi(self, scope, receive, send):
        await self._app(scope, receive, send)

    def fresh(self) -> HttpBank:
        """A new demo bank behind the gateway, and the agent's adapter to reach it."""
        self._app = create_gateway(MockBank())
        f = self.folder
        return HttpBank(f"https://127.0.0.1:{self.port}", str(f / "bank-ca.pem"), str(f / "agent.pem"),
                        str(f / "agent-key.pem"), changes=True)
