"""Command line interface: ``factorio-rl-gym start|list|stop``."""

import argparse
import sys
from collections.abc import Sequence

from factorio_rl_gym.servers import (
    DEFAULT_PORT,
    ServerError,
    list_servers,
    start_servers,
    stop_servers,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factorio-rl-gym", description="Manage Factorio servers.")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="start servers in Docker")
    start.add_argument("-n", "--count", type=int, default=1)
    start.add_argument("--port", type=int, default=DEFAULT_PORT, help="port of the first server")
    start.add_argument(
        "--mods", metavar="FOLDER", help="folder of Factorio mods, unpacked or zipped, to load"
    )
    commands.add_parser("list", help="show running servers")
    commands.add_parser("stop", help="stop and remove all servers")
    args = parser.parse_args(argv)

    try:
        if args.command == "stop":
            stop_servers()
            return 0
        servers = (
            start_servers(args.count, args.port, mods=args.mods)
            if args.command == "start"
            else list_servers()
        )
    except (ServerError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    for server in servers:
        print(f"{server.name}  127.0.0.1:{server.port}")
    return 0
