from __future__ import annotations

import argparse
import logging

from aha import __version__

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
)
logger = logging.getLogger(__name__)


def schema(direction: str) -> None:
    """输出当前线协议的 JSON Schema。"""
    import json

    from aha.contracts import (
        AHA_REALTIME_CLIENT_EVENT_ADAPTER,
        AHA_REALTIME_SERVER_EVENT_ADAPTER,
    )

    adapters = {
        "client": AHA_REALTIME_CLIENT_EVENT_ADAPTER,
        "server": AHA_REALTIME_SERVER_EVENT_ADAPTER,
    }
    print(json.dumps(adapters[direction].json_schema(), ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(prog="aha", description="Audio Harness SDK 工具。")
    commands = parser.add_subparsers(dest="command")
    version_help = "输出 SDK 版本。"
    commands.add_parser("version", help=version_help, description=version_help)
    schema_help = "输出当前线协议的 JSON Schema。"
    schema_parser = commands.add_parser(
        "schema", help=schema_help, description=schema_help, allow_abbrev=False
    )
    schema_parser.add_argument(
        "--direction",
        choices=("client", "server"),
        default="server",
        help="协议方向（默认：%(default)s）",
    )

    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        parser.exit(2)
    if args.command == "version":
        print(__version__)
    else:
        schema(args.direction)


if __name__ == "__main__":
    main()
