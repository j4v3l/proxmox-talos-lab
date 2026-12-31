"""Reconcile the lab's named root Ingresses without a cluster-wide Secret watch."""

import base64
import hashlib
import json
import os
import re
import signal
import ssl
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

AUTH = Path("/var/run/secrets/kubernetes.io/serviceaccount")
CONFIG = Path("/etc/edge")
RUN = Path("/run/edge")
API = "https://kubernetes.default.svc"
ADMIN = "http://127.0.0.1:2019/load"


def kube(path, update=None):
    data = json.dumps(update).encode() if update else None
    req = Request(API + path, data=data, method="PATCH" if update else "GET")
    req.add_header("Authorization", "Bearer " + (AUTH / "token").read_text().strip())
    if update:
        req.add_header("Content-Type", "application/merge-patch+json")
    with urlopen(
        req, context=ssl.create_default_context(cafile=AUTH / "ca.crt"), timeout=6
    ) as r:
        return json.load(r)


def certificate(namespace, name):
    data = kube(f"/api/v1/namespaces/{namespace}/secrets/{name}")["data"]
    cert = base64.b64decode(data["tls.crt"], validate=True)
    key = base64.b64decode(data["tls.key"], validate=True)
    # Publish new material in tmpfs before asking Caddy to replace working routes.
    stem = RUN / (namespace + "-" + name + "-" + hashlib.sha256(cert).hexdigest()[:16])
    for suffix, content in ((".pem", cert), (".key", key)):
        path = Path(str(stem) + suffix)
        if not path.exists():
            tmp = path.with_suffix(".new")
            tmp.write_bytes(content)
            tmp.replace(path)
    return f"{stem}.pem {stem}.key"


def site(host, target, pair, redirect, protected=False):
    auth = ""
    if protected:
        digest = Path("/etc/web-auth/hash").read_text().strip()
        if not re.fullmatch(r"\$2[aby]\$[0-9]{2}\$[./a-zA-Z0-9]{53}", digest):
            raise ValueError("invalid dashboard credential")
        auth = f"basic_auth {{\n  labadmin {digest}\n }}"
        redirect = True
    proxy = f"reverse_proxy {target} {{\n header_up X-Real-IP {{remote_host}}\n }}"
    plain = "redir https://{host}{uri} 308" if redirect else proxy
    return f"""
http://{host}:8080 {{
 import access
 route {{
  crowdsec
  {plain}
 }}
}}
https://{host}:8443 {{
 tls {pair}
 import access
 route {{
  crowdsec
  {auth}
  {proxy}
 }}
}}
"""


def render(settings):
    parts = [(CONFIG / "Caddyfile").read_text()]
    pairs, updates, served = {}, [], set()
    for ns, rules in settings["routes"].items():
        for name, policy in rules.items():
            path = f"/apis/networking.k8s.io/v1/namespaces/{ns}/ingresses/{name}"
            try:
                obj = kube(path)
            except HTTPError as err:
                if err.code == 404:
                    continue
                raise
            spec = obj["spec"]
            if spec.get("ingressClassName") != "caddy":
                continue
            for rule in spec["rules"]:
                host = rule["host"]
                domains = (settings["domain"], settings["address"] + ".sslip.io")
                if host in served or host not in {
                    policy["prefix"] + "." + d for d in domains
                }:
                    raise ValueError("unapproved hostname")
                (route,) = rule["http"]["paths"]
                if route["path"] != "/" or route["pathType"] not in {
                    "Prefix",
                    "ImplementationSpecific",
                }:
                    raise ValueError("expected a single root route")
                backend = route["backend"]["service"]
                service = backend["name"]
                if not re.fullmatch("[a-z0-9][-a-z0-9]*", service):
                    raise ValueError("invalid service")
                port = backend["port"].get("number")
                if port is None and backend["port"].get("name") == policy.get(
                    "portName"
                ):
                    port = policy["port"]
                if not isinstance(port, int) or not 1 <= port <= 65535:
                    raise ValueError("invalid port")
                target = f"{service}.{ns}.svc.cluster.local:{port}"
                if policy.get("h2c"):
                    target = "h2c://" + target
                tls = next(
                    (
                        x["secretName"]
                        for x in spec.get("tls", [])
                        if host in x["hosts"]
                    ),
                    None,
                )
                if tls != policy.get("tls"):
                    raise ValueError("unexpected TLS reference")
                ref = (ns, tls) if tls else (settings["namespace"], "lab-ingress")
                if ref not in pairs:
                    try:
                        pairs[ref] = certificate(*ref)
                    except HTTPError as exc:
                        if tls or exc.code != 404:
                            raise
                        # Support a fresh cluster while cert-manager issues its first chain.
                        pairs[ref] = certificate(settings["namespace"], "caddy-fallback")
                redirect = bool(tls) or policy.get("httpsOnly", False)
                parts.append(site(host, target, pairs[ref], redirect, policy.get("protected", False)))
                served.add(host)
            addresses = obj.get("status", {}).get("loadBalancer", {}).get("ingress", [])
            if (
                settings["defaultClass"]
                and settings["publish"]
                and [i.get("ip") for i in addresses] != [settings["address"]]
            ):
                updates.append(path + "/status")
    return "".join(parts).encode(), updates, len(served)


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    os.umask(0o077)
    settings = json.loads((CONFIG / "routes.json").read_text())
    active = RUN / "Caddyfile"
    while True:
        try:
            config, updates, count = render(settings)
            if not active.exists() or active.read_bytes() != config:
                tmp = RUN / "pending"
                tmp.write_bytes(config)
                if active.exists():
                    request = Request(
                        ADMIN, data=config, headers={"Content-Type": "text/caddyfile"}
                    )
                    with urlopen(request, timeout=20):
                        pass
                tmp.replace(active)
                print(f"Published {count} hosts", flush=True)
            if os.environ["HOSTNAME"].endswith("-0"):
                for path in updates:
                    kube(
                        path,
                        {
                            "status": {
                                "loadBalancer": {
                                    "ingress": [{"ip": settings["address"]}]
                                }
                            }
                        },
                    )
            (RUN / "reconciled").touch()
            time.sleep(45)
        except (OSError, KeyError, ValueError, TypeError) as err:
            # Never log API response bodies, key material or the adapted Caddy config.
            print(
                "Retrying route reconciliation",
                type(err).__name__,
                getattr(err, "code", ""),
                flush=True,
            )
            time.sleep(8)


if __name__ == "__main__":
    main()
