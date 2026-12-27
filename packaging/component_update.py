#!/usr/bin/env python3
"""Prepare, check and manually stage K2 Unhinged components. No installation or service changes."""

import argparse
import json
from pathlib import Path
import sys
import tarfile
import time

from component_updates import feed
from component_updates.client import Client
from component_updates.manifest import MAX_METADATA, decode, require
from component_updates.notifications import RETRY_INTERVAL
from component_updates.publish import inside, prepare
from component_updates.watch import Watcher


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    sign = commands.add_parser('sign', help='Build and locally sign a new release directory')
    for name in ('plan', 'source', 'output', 'private-key', 'public-key'):
        sign.add_argument('--' + name, type=Path, required=True)
    sign.add_argument('--valid-days', type=int, default=30)
    for action, help_text in (
        ('check', 'Review the signed release for this inventory'),
        ('watch', 'Check automatically and emit a JSON notice on stdout'),
        ('stage', 'Download the reviewed release without installing it'),
    ):
        command = commands.add_parser(action, help=help_text)
        for name in ('public-key', 'inventory', 'state'):
            command.add_argument('--' + name, type=Path, required=True)
        source = command.add_mutually_exclusive_group(required=True)
        source.add_argument('--local-feed', type=Path, help='Offline release directory')
        source.add_argument('--github', action='store_true', help='Use the public Unhinged release')
        if action == 'stage':
            command.add_argument('--confirm', required=True, help='Exact release ID from check')
    return parser.parse_args(argv)


def emit(event):
    print(json.dumps(event, ensure_ascii=False, sort_keys=True), flush=True)
    return True


def watch(client):
    watcher = Watcher(client)
    while True:
        retry_notice = False
        try:
            watcher.poll()
        except (ValueError, OSError) as error:
            print(f'Component check failed: {error}', file=sys.stderr, flush=True)
        else:
            try:
                # Terminal output is always available. A display adapter supplies printer idle state.
                watcher.notify(True, lambda offer: emit({'event': 'update_available', **offer}))
            except (ValueError, OSError) as error:
                retry_notice = True
                print(f'Component notice failed: {error}', file=sys.stderr, flush=True)
        delay = max(1, watcher.schedule.next_check - time.monotonic())
        time.sleep(min(delay, RETRY_INTERVAL) if retry_notice else delay)


def run(args):
    if args.action == 'sign':
        with args.plan.open('rb') as source:
            plan = decode(source.read(MAX_METADATA + 1))
        release_id = prepare(plan, args.source, args.output, args.private_key, args.public_key, args.valid_days)
        return emit({'event': 'signed', 'release_id': release_id})
    if args.local_feed:
        require(not inside(args.public_key, args.local_feed), 'Use an independently trusted public key')
        require(not inside(args.inventory, args.local_feed), 'Keep the inventory outside the release')
        require(not inside(args.state, args.local_feed), 'Keep update state outside the release')
    client = Client(args.public_key, args.inventory, args.state,
                    feed.github if args.github else feed.offline(args.local_feed))
    if args.action == 'check':
        offer = client.check()
        return emit({'event': 'update_available', **offer.summary()} if offer else {'event': 'current'})
    if args.action == 'stage':
        client.stage(args.confirm)
        return emit({'event': 'staged', 'release_id': args.confirm, 'installed': False})
    watch(client)


if __name__ == '__main__':
    try:
        run(arguments(sys.argv[1:]))
    except (OSError, ValueError, tarfile.TarError) as error:
        sys.exit(f'Component update failed: {error}')
    except KeyboardInterrupt:
        sys.exit(130)
