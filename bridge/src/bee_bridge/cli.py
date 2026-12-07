from __future__ import annotations

import argparse
import asyncio
import json
import logging
import platform
from pathlib import Path

import httpx

from bee_bridge.client import BridgeClient
from bee_bridge.config import DEFAULT_CONFIG_PATH, load_config, save_config
from bee_bridge.providers.registry import ProviderRegistry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")


def _cmd_pair(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    cfg.server_url = args.server.rstrip("/")
    cfg.token = args.token.strip()
    cfg.device_name = args.name or cfg.device_name or platform.node()
    if args.connect_host is not None:
        cfg.connect_host = args.connect_host.strip() or None
    if args.allow_root:
        cfg.allowed_roots = [str(Path(p).expanduser().resolve()) for p in args.allow_root]
    saved = save_config(cfg, Path(args.config))
    print(f"Paired config saved to {saved}")
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    registry = ProviderRegistry(cfg)
    report = asyncio.run(registry.probe_all())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    url = f"http://127.0.0.1:{cfg.local_status_port}/status"
    try:
        resp = httpx.get(url, timeout=3.0)
        resp.raise_for_status()
        print(resp.text)
        return 0
    except Exception as exc:
        print(json.dumps({"connected": False, "error": f"Bridge daemon not reachable at {url}: {exc}"}, ensure_ascii=False))
        return 1


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    if not cfg.token:
        print("Error: bridge token is empty. Run `bee-bridge pair --server <url> --token <token>` first.")
        return 1
    client = BridgeClient(cfg)
    try:
        asyncio.run(client.run_forever())
    except KeyboardInterrupt:
        pass
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="bee-bridge", description="bee-work lightweight bridge & status agent")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to bridge.json")
    sub = parser.add_subparsers(dest="command", required=True)

    pair_p = sub.add_parser("pair", help="Pair this device with a bee-work server")
    pair_p.add_argument("--server", required=True, help="Server base URL")
    pair_p.add_argument("--token", required=True, help="Device bridge token")
    pair_p.add_argument("--name", default="", help="Display name for this device")
    pair_p.add_argument("--connect-host", default=None, help="Optional underlying TCP/TLS connect host")
    pair_p.add_argument("--allow-root", action="append", default=[], help="Allowed root directory (repeatable)")
    pair_p.set_defaults(func=_cmd_pair)

    probe_p = sub.add_parser("probe", help="Probe local personal Agent providers and drivers")
    probe_p.set_defaults(func=_cmd_probe)

    status_p = sub.add_parser("status", help="Query running local bridge daemon status")
    status_p.set_defaults(func=_cmd_status)

    run_p = sub.add_parser("run", help="Run the bridge daemon")
    run_p.set_defaults(func=_cmd_run)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
