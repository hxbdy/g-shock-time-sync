"""コマンドライン: python -m gshock_sync [sync|unpair]"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from .client import GShockError, SyncOptions, sync_time, unpair


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--timeout", type=float, default=60.0,
                        help="腕時計を探す待ち時間 [秒] (既定: 60)")
    common.add_argument("-v", "--verbose", action="store_true", help="通信の詳細を表示する")

    parser = argparse.ArgumentParser(
        prog="python -m gshock_sync",
        description="旧世代 G-SHOCK (GB-6900AA 系) を PC から時刻合わせする",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("sync", parents=[common], help="時刻を合わせる (既定)")
    sub.add_parser("unpair", parents=[common], help="PC 側のペアリング情報を削除する")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("sync", "unpair", "-h", "--help"):
        argv.insert(0, "sync")
    args = build_parser().parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(message)s",
        datefmt="%H:%M:%S",
    )
    if not args.verbose:
        logging.getLogger("bleak").setLevel(logging.WARNING)

    opts = SyncOptions(scan_timeout=args.timeout)
    try:
        if args.command == "unpair":
            removed = asyncio.run(unpair(opts))
            print("ペアリングを解除しました" if removed else "ペアリングされていませんでした")
            return 0

        written = asyncio.run(sync_time(opts))
        print(f"時刻を合わせました: {written:%Y-%m-%d %H:%M:%S}")
        return 0
    except GShockError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception as e:  # noqa: BLE001
        if args.verbose:
            raise
        print(f"エラー: {type(e).__name__}: {e}", file=sys.stderr)
        print("(詳しくは -v を付けて実行してください)", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
