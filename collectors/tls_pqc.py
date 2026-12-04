#!/usr/bin/env python3
"""
Quantum Qanary - Live Public PQ TLS Handshake Collector

Probes public TLS 1.3 endpoints using pure-Python stdlib sockets (no OpenSSL 3.5+
dependency, works identically on GitHub Actions Ubuntu runners and local machines):
  1. Sends a TLS 1.3 ClientHello advertising X25519MLKEM768 (0x11ec) + X25519 (0x001d)
     and parses the ServerHello key_share / HelloRetryRequest selected group.
  2. Sends a classical-only X25519 ClientHello to verify whether classical X25519
     fallback is still accepted (a silent drop is an ORANGE signal).

Preserves prior output file on failure rather than writing empty/zero state.

Usage:
  python collectors/tls_pqc.py
  python collectors/tls_pqc.py --mock
"""

import argparse
import json
import os
import socket
import struct
import sys
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_PATH = os.path.join(BASE_DIR, "data", "live_signals", "tls_pqc.json")

GROUP_X25519 = 0x001D
GROUP_SECP256R1 = 0x0017
GROUP_SECP384R1 = 0x0018
GROUP_X25519MLKEM768 = 0x11EC
GROUP_SECP256R1MLKEM768 = 0x11EB
GROUP_SECP384R1MLKEM1024 = 0x11ED

GROUP_NAMES = {
    GROUP_X25519: "X25519",
    GROUP_SECP256R1: "secp256r1",
    GROUP_SECP384R1: "secp384r1",
    GROUP_X25519MLKEM768: "X25519MLKEM768",
    GROUP_SECP256R1MLKEM768: "SecP256r1MLKEM768",
    GROUP_SECP384R1MLKEM1024: "SecP384r1MLKEM1024",
}

KEY_SHARE_SIZES = {
    GROUP_X25519: 32,
    GROUP_X25519MLKEM768: 1216,  # 1184-byte ML-KEM-768 ek + 32-byte X25519 pubkey
    GROUP_SECP384R1MLKEM1024: 1665,  # 1568-byte ML-KEM-1024 ek + 97-byte P-384 point
}

HELLO_RETRY_RANDOM = bytes.fromhex(
    "cf21ad74e59a6111be1d8c021e65b891c2a211167abb8c5e079e09e2c8a8339c"
)

TARGETS = [
    {"host": "cloudflare.com", "label": "Cloudflare Edge"},
    {"host": "www.google.com", "label": "Google Edge"},
]


def _ext(ext_type, payload):
    return struct.pack("!HH", ext_type, len(payload)) + payload


def build_tls13_client_hello(hostname, supported_groups, offer_key_share_groups=None):
    """Build a minimal, standards-compliant TLS 1.3 ClientHello record.

    Offers supported_groups in preference order. Sends a dummy-size key_share for
    X25519 (or requested groups) so the server responds immediately with ServerHello
    or HelloRetryRequest naming the group it selects.
    """
    host_bytes = hostname.encode("ascii")
    sni_list = struct.pack("!BH", 0, len(host_bytes)) + host_bytes
    sni_ext = _ext(0x0000, struct.pack("!H", len(sni_list)) + sni_list)

    # supported_versions (0x002b): TLS 1.3 (0x0304)
    sv_ext = _ext(0x002B, struct.pack("!BH", 2, 0x0304))

    # supported_groups (0x000a)
    sg_body = b"".join(struct.pack("!H", g) for g in supported_groups)
    sg_ext = _ext(0x000A, struct.pack("!H", len(sg_body)) + sg_body)

    # signature_algorithms (0x000d)
    sig_algs = [0x0403, 0x0804, 0x0401, 0x0503, 0x0805, 0x0501, 0x0807]
    sa_body = b"".join(struct.pack("!H", s) for s in sig_algs)
    sa_ext = _ext(0x000D, struct.pack("!H", len(sa_body)) + sa_body)

    # key_share (0x0033): include a 32-byte X25519 key share (or empty to force HRR
    # naming the server's preferred group without computing an ML-KEM keypair).
    # Sending only an X25519 share when advertising X25519MLKEM768 + X25519 causes
    # PQ-capable servers to emit HelloRetryRequest selecting 0x11ec (X25519MLKEM768)
    # and classical-only servers to emit ServerHello selecting 0x001d (X25519).
    ks_entries = b""
    for g in (offer_key_share_groups or []):
        size = KEY_SHARE_SIZES.get(g, 32)
        key_bytes = os.urandom(size)
        ks_entries += struct.pack("!HH", g, len(key_bytes)) + key_bytes
    ks_ext = _ext(0x0033, struct.pack("!H", len(ks_entries)) + ks_entries)

    extensions = sni_ext + sv_ext + sg_ext + sa_ext + ks_ext

    # Cipher suites: TLS_AES_256_GCM_SHA384, TLS_AES_128_GCM_SHA256, TLS_CHACHA20_POLY1305_SHA256
    ciphers = struct.pack("!HHH", 0x1302, 0x1301, 0x1303)
    body = (
        struct.pack("!H", 0x0303)          # legacy_version TLS 1.2
        + os.urandom(32)                   # random
        + struct.pack("!B", 32) + os.urandom(32)  # legacy_session_id
        + struct.pack("!H", len(ciphers)) + ciphers
        + struct.pack("!BB", 1, 0)         # legacy_compression_methods = [null]
        + struct.pack("!H", len(extensions)) + extensions
    )

    # Handshake header: ClientHello (0x01) + 3-byte length
    handshake = struct.pack("!B", 1) + len(body).to_bytes(3, "big") + body
    # TLS record header: Handshake (0x16), legacy record version 0x0301
    return struct.pack("!BHH", 0x16, 0x0301, len(handshake)) + handshake


# TLS alert descriptions indicating explicit key-exchange / negotiation rejection
# (RFC 8446: handshake_failure=40, illegal_parameter=47, protocol_version=70, insufficient_security=71)
NEGOTIATION_REJECTION_ALERTS = {40, 47, 70, 71}


class TLSAlertError(ValueError):
    """Server actively rejected the TLS handshake with a TLS alert record."""

    def __init__(self, message, alert_desc=-1):
        super().__init__(message)
        self.alert_desc = alert_desc


def parse_server_hello_group(data):
    """Parse a TLS record stream and return (selected_group_id, is_hrr) or raise ValueError."""
    if len(data) < 5:
        raise ValueError("truncated TLS record header")
    content_type, _ver, rec_len = struct.unpack("!BHH", data[:5])
    if content_type == 0x15:  # Alert
        alert_desc = data[6] if len(data) >= 7 else -1
        raise TLSAlertError(f"TLS alert received (desc={alert_desc})", alert_desc=alert_desc)
    if content_type != 0x16:
        raise ValueError(f"unexpected TLS content type {content_type:#x}")
    rec = data[5:5 + rec_len]
    if len(rec) < 4 or rec[0] != 0x02:  # ServerHello
        raise ValueError("expected ServerHello handshake message")

    hs_len = int.from_bytes(rec[1:4], "big")
    sh = rec[4:4 + hs_len]
    if len(sh) < 38:
        raise ValueError("truncated ServerHello")

    server_random = sh[2:34]
    is_hrr = (server_random == HELLO_RETRY_RANDOM)
    pos = 34
    sid_len = sh[pos]
    pos += 1 + sid_len
    pos += 2  # cipher_suite
    pos += 1  # compression_method
    if pos + 2 > len(sh):
        raise ValueError("no ServerHello extensions")
    ext_total = struct.unpack("!H", sh[pos:pos + 2])[0]
    pos += 2
    end = pos + ext_total

    while pos + 4 <= end and pos + 4 <= len(sh):
        ext_type, ext_len = struct.unpack("!HH", sh[pos:pos + 4])
        pos += 4
        ext_val = sh[pos:pos + ext_len]
        pos += ext_len
        if ext_type == 0x0033 and len(ext_val) >= 2:  # key_share
            group_id = struct.unpack("!H", ext_val[:2])[0]
            return group_id, is_hrr

    raise ValueError("ServerHello missing key_share extension")


def probe_group(host, groups, offer_shares=None, timeout=10):
    """Open TCP:443, send ClientHello, return (group_name, group_id, is_hrr)."""
    hello = build_tls13_client_hello(host, groups, offer_key_share_groups=offer_shares)
    with socket.create_connection((host, 443), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(hello)
        buf = b""
        while len(buf) < 5:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
        if len(buf) >= 5:
            _, _, rec_len = struct.unpack("!BHH", buf[:5])
            while len(buf) < 5 + rec_len:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
    group_id, is_hrr = parse_server_hello_group(buf)
    name = GROUP_NAMES.get(group_id, f"0x{group_id:04x}")
    return name, group_id, is_hrr


def probe_target(host, label, timeout=10):
    """Probe both PQ preference and classical X25519 fallback for a single host."""
    # Offer PQ groups in supported_groups with empty key_share -> server returns HRR naming preferred group
    primary_name, primary_id, _ = probe_group(
        host,
        [GROUP_SECP384R1MLKEM1024, GROUP_X25519MLKEM768, GROUP_X25519],
        offer_shares=[],
        timeout=timeout,
    )
    # Check if classical X25519 alone is still accepted.
    # Only repeatable negotiation-rejection alerts (handshake_failure, insufficient_security, etc.)
    # mark fallback_ok=False; transient errors or unrelated alerts (internal_error, unrecognized_name)
    # leave fallback_ok=None (unknown) with fallback_alert_desc recorded so they never false-fire ORANGE.
    fb_name = None
    fallback_ok = None
    fallback_alert_desc = None
    try:
        fb_name, fb_id, _ = probe_group(
            host,
            [GROUP_X25519],
            offer_shares=[GROUP_X25519],
            timeout=timeout,
        )
        fallback_ok = (fb_id == GROUP_X25519)
    except TLSAlertError as e:
        fallback_alert_desc = e.alert_desc
        if e.alert_desc in NEGOTIATION_REJECTION_ALERTS:
            # Confirm repeatability before asserting fallback removal
            try:
                fb_name2, fb_id2, _ = probe_group(
                    host,
                    [GROUP_X25519],
                    offer_shares=[GROUP_X25519],
                    timeout=timeout,
                )
                fb_name = fb_name2
                fallback_ok = (fb_id2 == GROUP_X25519)
                fallback_alert_desc = None
            except TLSAlertError as e2:
                fallback_alert_desc = e2.alert_desc
                fallback_ok = False if e2.alert_desc in NEGOTIATION_REJECTION_ALERTS else None
            except Exception:
                fallback_ok = None
        else:
            fallback_ok = None
    except Exception:
        fallback_ok = None

    result = {
        "host": host,
        "label": label,
        "status": "ok",
        "negotiated_pq_group": primary_name,
        "negotiated_pq_group_id": f"0x{primary_id:04x}",
        "is_pq_hybrid": primary_id in (GROUP_X25519MLKEM768, GROUP_SECP256R1MLKEM768, GROUP_SECP384R1MLKEM1024),
        "x25519_fallback_accepted": fallback_ok,
        "fallback_group": fb_name,
    }
    if fallback_alert_desc is not None:
        result["fallback_alert_desc"] = fallback_alert_desc
    return result


def generate_mock(now):
    return {
        "metadata": {
            "source": "Direct TLS 1.3 handshake probe (mock)",
            "last_updated": now.strftime("%Y-%m-%d"),
            "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mock": True,
        },
        "targets": [
            {
                "host": t["host"],
                "label": t["label"],
                "status": "ok",
                "negotiated_pq_group": "X25519MLKEM768",
                "negotiated_pq_group_id": "0x11ec",
                "is_pq_hybrid": True,
                "x25519_fallback_accepted": True,
                "fallback_group": "X25519",
            }
            for t in TARGETS
        ],
    }


def collect_live(now=None, timeout=10):
    now = now or datetime.now(timezone.utc)
    results = []
    ok_count = 0
    for t in TARGETS:
        try:
            res = probe_target(t["host"], t["label"], timeout=timeout)
            ok_count += 1
            results.append(res)
        except Exception as e:
            results.append({
                "host": t["host"],
                "label": t["label"],
                "status": "error",
                "error": str(e),
                "negotiated_pq_group": None,
                "is_pq_hybrid": None,
                "x25519_fallback_accepted": None,
            })

    if ok_count == 0:
        raise RuntimeError("All TLS PQC probes failed")

    return {
        "metadata": {
            "source": "Direct TLS 1.3 handshake probe (stdlib socket)",
            "last_updated": now.strftime("%Y-%m-%d"),
            "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mock": False,
        },
        "targets": results,
    }


def main():
    parser = argparse.ArgumentParser(description="Probe public endpoints for live PQ TLS key exchange")
    parser.add_argument("--mock", action="store_true", help="Write deterministic mock snapshot")
    parser.add_argument("--dry-run", action="store_true", help="Print output without writing")
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    try:
        data = generate_mock(now) if args.mock else collect_live(now)
    except Exception as e:
        print(f"[ERROR] tls_pqc probe failed: {e}", file=sys.stderr)
        print("Previous tls_pqc.json left unchanged.", file=sys.stderr)
        sys.exit(1)

    for t in data["targets"]:
        print(f"  {t['host']}: pq={t.get('negotiated_pq_group')} fallback_x25519={t.get('x25519_fallback_accepted')} ({t['status']})")

    if args.dry_run:
        return

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    if not args.mock and os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as f:
                prior = json.load(f)
            if prior.get("targets") == data["targets"] and not prior.get("metadata", {}).get("mock"):
                print("TLS PQC probe unchanged; skipping no-op timestamp write.")
                return
        except (OSError, json.JSONDecodeError):
            pass

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print(f"Wrote {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
