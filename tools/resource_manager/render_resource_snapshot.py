#!/usr/bin/env python3
"""Render a captured server JSON/HTML snapshot with the current private inventory UI."""
import argparse
from html.parser import HTMLParser
import json
from pathlib import Path

from resource_inventory import publish
from resource_guidance import enrich, write_report

HERE = Path(__file__).resolve().parent


class SnapshotParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == 'script' and dict(attrs).get('id') == 'snapshotData':
            self.inside = True

    def handle_endtag(self, tag):
        if tag == 'script': self.inside = False

    def handle_data(self, data):
        if self.inside: self.parts.append(data)


def render(source, output):
    source, output = Path(source), Path(output)
    if source.stat().st_size > 64 * 1024 * 1024:
        raise ValueError('Snapshot exceeds 64 MiB')
    text = source.read_text(encoding='utf-8')
    if source.suffix.lower() == '.html':
        parser = SnapshotParser(); parser.feed(text)
        text = ''.join(parser.parts)
    value = json.loads(text)
    if value.get('schema') != 'sdfa-resource-inventory/v1' or not isinstance(value.get('resources'), list):
        raise ValueError('Unsupported inventory snapshot')
    # Preserve original host/time/evidence: this is a render, never a new server scan.
    enrich(value, HERE / 'collection-manifest.json')
    publish(value, output)
    write_report(value, output)
    return value


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', type=Path)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    value = render(args.input, args.output)
    print('[RENDERED] {} originalServerSnapshot={}'.format(args.output / 'index.html', value['generatedAt']))


if __name__ == '__main__': main()
