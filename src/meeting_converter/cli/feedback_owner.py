"""MeetingConverter's public F4 command and JSON response boundary."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from ..feedback.action_store import SqliteActionStore
from ..feedback.local_diagnostics import (
    DiagnosticArgumentParser,
    bootstrap_runtime,
    diagnosed_command,
    record_event,
    record_failure,
)
from ..feedback.owner import (
    ACTIONS,
    OwnerRuntime,
    encode_response,
    public_action_receipt,
    publication_version,
    unique_keys,
)


@diagnosed_command("feedback-owner")
def main(argv=None):
    try:
        bootstrap_runtime()
    except Exception as error:
        record_failure("initialize", error)
        response = encode_response({"state": "unknown", "error_type": type(error).__name__})
        print(response)  # protocol-stdout: the owner command's machine response
        return 2
    parser = DiagnosticArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--sidecar", action="append", type=Path, default=[])
    parser.add_argument("--sidecar-dir", action="append", type=Path, default=[])
    commands = parser.add_subparsers(dest="action", required=True)
    for action in (*ACTIONS, "reconcile"):
        commands.add_parser(action)
    for action in ("get-action", "get-publication"):
        commands.add_parser(action).add_argument("action_id")
    args = parser.parse_args(argv)
    owner = OwnerRuntime(SqliteActionStore(args.db), args.sidecar, args.sidecar_dir)
    exit_code = 0
    try:
        if args.action.startswith("get-"):
            receipt = owner.read(args.action_id)
            payload = {}
            if receipt is not None:
                if args.action == "get-action":
                    payload = {"receipt": public_action_receipt(receipt)}
                elif receipt.get("kind", receipt.get("request", {}).get("kind")) == "repair":
                    publication = receipt.get("publication")
                    if publication is not None and publication_version(publication) == receipt["result"].get("fixed_version"):
                        payload = {"publication": publication}
        else:
            payload = owner.dispatch(args.action, json.load(sys.stdin, object_pairs_hook=unique_keys))
            if payload.get("state") == "unknown":
                record_event(args.action, "unconfirmed")
        response = encode_response(payload)
    except (ValueError, OSError, sqlite3.Error, RecursionError) as error:
        record_failure(args.action, error)
        response = encode_response({"state": "unknown", "error_type": type(error).__name__})
        exit_code = 2
    print(response)  # protocol-stdout: the owner command's machine response
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
