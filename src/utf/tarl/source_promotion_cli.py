"""Local command surface for the disposable protected source store."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from utf.tarl.authority import AuthorityClaim
from utf.tarl.context import ContextResolutionError, load_context_json
from utf.tarl.core import SafeExpr
from utf.tarl.keystore import KEY_FORMAT, KeyFile
from utf.tarl.source_promotion import (
    MAX_METADATA_BYTES,
    MAX_SNAPSHOT_BYTES,
    PromotionReview,
    Revision,
    SourceSnapshot,
    SourceStore,
    SourceStoreDenied,
    draft_grant,
    promotion_grant,
)


def register(parser: argparse.ArgumentParser) -> None:
    modes = parser.add_subparsers(dest="mode", required=True)
    init = modes.add_parser(
        "init", help="Create a disposable store with independent public issuers"
    )
    init.add_argument("store", type=Path)
    for flag in ("snapshot", "policy", "draft-issuer", "review-issuer"):
        init.add_argument("--" + flag, required=True)

    head = modes.add_parser("head", help="Read the protected source revision")
    head.add_argument("store", type=Path)
    head.add_argument("--include-source", action="store_true")

    staged = modes.add_parser(
        "stage", help="Submit a private draft against an exact base receipt"
    )
    staged.add_argument("store", type=Path)
    for flag in ("base", "snapshot", "claim"):
        staged.add_argument("--" + flag, required=True)

    inspect = modes.add_parser(
        "inspect-draft", help="Inspect the exact draft as a trusted reviewer"
    )
    inspect.add_argument("store", type=Path)
    inspect.add_argument("draft_id")

    promote = modes.add_parser("promote", help="Promote the exact reviewed draft")
    promote.add_argument("store", type=Path)
    promote.add_argument("--review", required=True)
    promote.add_argument("--claim", required=True)

    halt = modes.add_parser(
        "halt", help="Close draft and promotion admission on the disposable store"
    )
    halt.add_argument("store", type=Path)

    scope = modes.add_parser(
        "draft-grant", help="Print the scope to sign for a draft submission"
    )
    scope.add_argument("base")
    scope = modes.add_parser(
        "promotion-grant", help="Print the scope to sign for a reviewed draft"
    )
    scope.add_argument("review")


def _read(path: str, limit: int = MAX_METADATA_BYTES) -> str:
    with Path(path).open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise SourceStoreDenied(f"source-store input exceeds the byte limit: {path}")
    return data.decode("utf-8")


def _issuer(path: str) -> KeyFile:
    encoded = load_context_json(_read(path))
    if (
        type(encoded) is not dict
        or encoded.get("format") != KEY_FORMAT
        or encoded.get("alg") != "ed25519"
        or "private_key" in encoded
    ):
        raise SourceStoreDenied("expected a public-only Ed25519 issuer key file")
    return KeyFile(encoded["key_id"], encoded["role"], encoded["public_key"])


def _base(path: str) -> Revision:
    encoded = load_context_json(_read(path, MAX_SNAPSHOT_BYTES + MAX_METADATA_BYTES))
    if type(encoded) is not dict or type(encoded.get("revision")) is not dict:
        raise SourceStoreDenied("expected a source-store head receipt")
    return Revision(**encoded["revision"])


def run(args: argparse.Namespace) -> None:
    try:
        if args.mode == "draft-grant":
            print(draft_grant(_base(args.base)))
            return
        if args.mode == "promotion-grant":
            print(promotion_grant(PromotionReview.from_json(_read(args.review))))
            return
        store = SourceStore(args.store)
        if args.mode == "init":
            store = SourceStore.initialize(
                args.store,
                SourceSnapshot.from_json(_read(args.snapshot, MAX_SNAPSHOT_BYTES)),
                _read(args.policy),
                _issuer(args.draft_issuer),
                _issuer(args.review_issuer),
            )
            result = store.head()
        elif args.mode == "head":
            result = store.head(include_source=args.include_source)
        elif args.mode == "stage":
            result = asdict(
                store.stage(
                    _base(args.base),
                    SourceSnapshot.from_json(_read(args.snapshot, MAX_SNAPSHOT_BYTES)),
                    AuthorityClaim.from_json(_read(args.claim)),
                )
            )
        elif args.mode == "inspect-draft":
            draft, source = store.inspect_draft(args.draft_id)
            result = {"draft": asdict(draft), "files": source.files()}
        elif args.mode == "promote":
            result = asdict(
                store.promote(
                    PromotionReview.from_json(_read(args.review)),
                    AuthorityClaim.from_json(_read(args.claim)),
                )
            )
        else:
            store.halt()
            return
        print(json.dumps(result, sort_keys=True))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        ContextResolutionError,
        RecursionError,
        SafeExpr.ParseError,
    ) as exc:
        print(f"Source store refused: {exc}", file=sys.stderr)
        sys.exit(2)
