from __future__ import annotations

import ipaddress
import json
import os
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


APP_DIR = Path(__file__).resolve().parent
CERT_DIR = APP_DIR / "certs"
CA_KEY_PATH = CERT_DIR / "local-dev-ca-key.pem"
CA_CERT_PEM_PATH = CERT_DIR / "local-dev-ca.pem"
CA_CERT_CRT_PATH = CERT_DIR / "local-dev-ca.crt"
SERVER_KEY_PATH = CERT_DIR / "chat-server-key.pem"
SERVER_CERT_PATH = CERT_DIR / "chat-server-cert.pem"
SERVER_META_PATH = CERT_DIR / "chat-server-meta.json"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def detect_hostnames() -> list[str]:
    names = {"localhost"}
    raw = os.getenv("COMPUTERNAME") or socket.gethostname() or ""
    raw = raw.strip()
    if raw:
        names.add(raw)
        names.add(raw.lower())
        names.add(f"{raw}.local")
        names.add(f"{raw.lower()}.local")
    return sorted(name for name in names if name)


def detect_ipv4_addresses() -> list[str]:
    ip_values = {"127.0.0.1"}

    override = os.getenv("CHAT_LAN_IPS", "").strip()
    if override:
        for item in override.split(","):
            value = item.strip()
            if value:
                ip_values.add(value)

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip_values.add(sock.getsockname()[0])
    except OSError:
        pass

    try:
        hostname = socket.gethostname()
        for result in socket.getaddrinfo(hostname, None, family=socket.AF_INET):
            candidate = result[4][0]
            if candidate:
                ip_values.add(candidate)
    except OSError:
        pass

    filtered = []
    for value in ip_values:
        try:
            ip_obj = ipaddress.ip_address(value)
        except ValueError:
            continue
        if ip_obj.version != 4:
            continue
        if value.startswith("169.254."):
            continue
        filtered.append(str(ip_obj))
    return sorted(set(filtered))


def load_pem_cert(path: Path) -> x509.Certificate | None:
    if not path.exists():
        return None
    return x509.load_pem_x509_certificate(path.read_bytes())


def load_pem_private_key(path: Path):
    if not path.exists():
        return None
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def ensure_ca() -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    existing_key = load_pem_private_key(CA_KEY_PATH)
    existing_cert = load_pem_cert(CA_CERT_PEM_PATH)
    if existing_key is not None and existing_cert is not None:
        return existing_key, existing_cert

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "ComfyUI Local Dev Root CA"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Local Dev"),
    ])
    now = utc_now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )

    CA_KEY_PATH.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pem_bytes = cert.public_bytes(serialization.Encoding.PEM)
    CA_CERT_PEM_PATH.write_bytes(pem_bytes)
    CA_CERT_CRT_PATH.write_bytes(pem_bytes)
    return key, cert


def build_server_metadata(hostnames: list[str], ip_addresses: list[str]) -> dict:
    return {
        "hostnames": hostnames,
        "ip_addresses": ip_addresses,
    }


def should_regenerate_server_cert(metadata: dict) -> bool:
    if not SERVER_KEY_PATH.exists() or not SERVER_CERT_PATH.exists() or not SERVER_META_PATH.exists():
        return True
    try:
        existing_meta = json.loads(SERVER_META_PATH.read_text(encoding="utf-8"))
    except Exception:
        return True
    if existing_meta != metadata:
        return True
    try:
        cert = load_pem_cert(SERVER_CERT_PATH)
        if cert is None:
            return True
        if cert.not_valid_after_utc <= utc_now() + timedelta(days=14):
            return True
    except Exception:
        return True
    return False


def generate_server_cert(ca_key, ca_cert, hostnames: list[str], ip_addresses: list[str]) -> x509.Certificate:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, hostnames[0] if hostnames else "localhost"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Local Dev"),
    ])
    san_items = [x509.DNSName(name) for name in hostnames]
    san_items.extend(x509.IPAddress(ipaddress.ip_address(value)) for value in ip_addresses)
    now = utc_now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(san_items), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    SERVER_KEY_PATH.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    SERVER_CERT_PATH.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert


def main() -> int:
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    hostnames = detect_hostnames()
    ip_addresses = detect_ipv4_addresses()
    metadata = build_server_metadata(hostnames, ip_addresses)
    ca_key, ca_cert = ensure_ca()

    regenerated = False
    if should_regenerate_server_cert(metadata):
        generate_server_cert(ca_key, ca_cert, hostnames, ip_addresses)
        SERVER_META_PATH.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        regenerated = True

    payload = {
        "ca_cert": str(CA_CERT_CRT_PATH),
        "server_cert": str(SERVER_CERT_PATH),
        "server_key": str(SERVER_KEY_PATH),
        "hostnames": hostnames,
        "ip_addresses": ip_addresses,
        "regenerated": regenerated,
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
