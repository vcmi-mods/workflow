#!/usr/bin/env python3
"""Non-destructive VCMI English export refresh, preserving submod ownership."""
import argparse
import json
from pathlib import Path, PurePosixPath
import sys
import tempfile


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON key: {key!r}')
        result[key] = value
    return result


def load(path):
    text = path.read_text(encoding='utf-8-sig')
    try:
        return json.loads(text, object_pairs_hook=unique_pairs)
    except json.JSONDecodeError:
        import jstyleson
        return jstyleson.loads(text, object_pairs_hook=unique_pairs)


def strings(path):
    data = load(path)
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError(f'Expected a flat string dictionary: {path}')
    return data


def ci_path(root, relative):
    p = PurePosixPath(str(relative).replace('\\', '/'))
    if p.is_absolute() or '..' in p.parts or ':' in str(p) or not p.parts:
        raise ValueError(f'Invalid relative resource path: {relative}')
    current = root
    for part in p.parts:
        matches = [x for x in current.iterdir() if x.name.casefold() == part.casefold()] if current.is_dir() else []
        if len(matches) > 1:
            raise ValueError(f'Ambiguous case-insensitive path: {current / part}')
        current = matches[0] if matches else current / part
        if current.is_symlink():
            raise ValueError(f'Unexpected symlink: {current}')
    return current


def mods(root):
    manifest = ci_path(root, 'mod.json')
    if not manifest.is_file():
        return
    yield root, manifest
    sub = ci_path(root, 'Mods')
    if sub.is_dir():
        for d in sorted(sub.iterdir()):
            if d.is_symlink():
                raise ValueError(f'Unexpected submod symlink: {d}')
            if d.is_dir():
                yield from mods(d)


def write(path, data):
    if path.exists() and strings(path) == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(json.dumps(data, ensure_ascii=False, indent='\t', separators=(',', ' : ')) + '\n')
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def refresh(root, export):
    root, export = root.resolve(), export.resolve()
    if root == export or export.is_relative_to(root) or root.is_relative_to(export):
        raise ValueError('Export must be a separate directory')
    if not export.is_dir():
        raise ValueError(f'Missing export directory: {export}')
    known = {d.relative_to(root).as_posix().casefold(): d for d, _ in mods(root)}
    plans, seen = [], set()
    for src in sorted(export.rglob('*')):
        if src.is_symlink():
            raise ValueError(f'Unexpected export symlink: {src}')
        if not src.is_file():
            continue
        rel = src.relative_to(export)
        if tuple(s.casefold() for s in rel.parts[-3:]) != ('content', 'translation', 'english.json'):
            raise ValueError(f'Unexpected export file: {rel}')
        owner = PurePosixPath(*rel.parts[:-3]).as_posix().casefold()
        if owner not in known:
            raise ValueError(f'Export refers to unknown submod: {rel}')
        dest = ci_path(known[owner], 'content/translation/english.json')
        folded = str(dest).casefold()
        if folded in seen:
            raise ValueError(f'Duplicate export destination: {rel}')
        seen.add(folded)
        incoming = strings(src)
        existing = strings(dest) if dest.exists() else {}
        new = {k: v for k, v in incoming.items() if k not in existing}
        changed = sorted(k for k, v in incoming.items() if k in existing and existing[k] != v)
        omitted = sorted(k for k in existing if k not in incoming)
        plans.append((dest, {**existing, **new}, len(new), changed, omitted))
    if not plans:
        raise ValueError('Empty English export; refusing refresh')
    # Validate all export files and destinations before any write.
    for dest, data, added, changed, omitted in plans:
        print(f'{dest.relative_to(root)}: +{added}; preserved {len(changed)} changed and {len(omitted)} omitted keys')
        for key in changed:
            print(f'  REVIEW changed source value: {key}')
        for key in omitted:
            print(f'  REVIEW missing from export: {key}')
        write(dest, data)


def check_references(root):
    errors, checked, nmods = [], 0, 0
    for owner, manifest in mods(root):
        nmods += 1
        config = load(manifest)
        content = ci_path(owner, 'content')
        sections = [('base', config)] + [(k, v) for k, v in config.items() if isinstance(v, dict) and 'translations' in v]
        for language, section in sections:
            refs = section.get('translations', [])
            if not isinstance(refs, list):
                raise ValueError(f'Expected translations array in {manifest} [{language}]')
            for reference in refs:
                if not isinstance(reference, str):
                    raise ValueError(f'Non-string translation reference in {manifest}')
                path = ci_path(content, reference if reference.lower().endswith('.json') else reference + '.json')
                checked += 1
                if not path.is_file():
                    errors.append(f'{manifest.relative_to(root)} [{language}]: {reference}')
                else:
                    strings(path)
    if not nmods:
        raise ValueError('No mod.json found')
    if errors:
        raise ValueError('Missing translation references:\n' + '\n'.join(errors))
    print(f'PASS: {checked} translation references in {nmods} mod manifests')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['refresh', 'check'])
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--export', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'refresh':
            if args.export is None:
                parser.error('refresh requires --export')
            refresh(args.root, args.export)
        else:
            check_references(args.root.resolve())
    except (ValueError, OSError) as exc:
        print(f'Localization refresh failure: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
