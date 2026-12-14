import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import localization_refresh as loc


class LocalizationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'repo'
        self.export = Path(temp.name) / 'export'
        self.master = self.root / 'content/translation/english.json'
        self.sub = self.root / 'Mods' / 'CaseSensitive'
        self.scope = self.sub / 'Content/translation/english.json'
        self.put(self.root / 'mod.json', {'name': 'Root', 'english': {'translations': ['translation/english.json']}})
        self.put(self.master, {'own.a': 'Existing', 'own.b': 'Keep omitted'})
        self.put(self.sub / 'mod.json', {'translations': ['translation/english.json']})
        self.put(self.scope, {'core.override': 'Conditional only'})

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')

    def quiet(self, fn, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*args)

    def root_export(self, value):
        self.put(self.export / 'Content/translation/english.json', value)

    def refresh(self):
        return self.quiet(loc.refresh, self.root, self.export)

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def test_additive_case_insensitive_scoped_and_idempotent(self):
        self.root_export({'own.a': 'Changed', 'own.c': 'New'})
        self.put(self.export / 'Mods/casesensitive/Content/translation/english.json', {'core.override': 'Changed', 'scope.new': 'New scoped'})
        self.refresh()
        self.assertEqual(loc.strings(self.master), {'own.a': 'Existing', 'own.b': 'Keep omitted', 'own.c': 'New'})
        self.assertEqual(loc.strings(self.scope), {'core.override': 'Conditional only', 'scope.new': 'New scoped'})
        before = self.snapshot()
        self.refresh()
        self.assertEqual(before, self.snapshot())

    def test_omitted_file_and_manual_language_files_preserved(self):
        self.root_export({'own.a': 'Existing'})
        self.put(self.sub / 'Content/config/translations/english.json', {'legacy': 'Manual English'})
        self.put(self.sub / 'Content/translation/balanceEnglish.json', {'legacy': 'Manual balance'})
        self.put(self.sub / 'Content/translation/polish.json', {'legacy': 'Polski'})
        before = self.snapshot()
        self.refresh()
        self.assertEqual(before, self.snapshot())

    def test_unknown_owner_rejected_before_writes(self):
        self.root_export({'own.c': 'New'})
        self.put(self.export / 'Mods/Unknown/Content/translation/english.json', {'x': 'y'})
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.refresh()
        self.assertEqual(before, self.snapshot())

    def test_empty_export_rejected(self):
        self.export.mkdir()
        with self.assertRaises(ValueError):
            self.refresh()

    def test_non_dictionary_rejected(self):
        self.root_export({'own.c': {'not': 'a string'}})
        with self.assertRaises(ValueError):
            self.refresh()

    def test_duplicate_keys_rejected(self):
        self.root_export({})
        (self.export / 'Content/translation/english.json').write_text('{"a":"A","a":"B"}', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.refresh()

    def test_nested_submod_ownership(self):
        nested = self.sub / 'Mods' / 'Variant'
        self.put(nested / 'mod.json', {})
        self.put(self.export / 'Mods/casesensitive/Mods/variant/Content/translation/english.json', {'core.override': 'Nested'})
        self.refresh()
        self.assertEqual(loc.strings(nested / 'content/translation/english.json'), {'core.override': 'Nested'})
        self.assertNotIn('core.override', loc.strings(self.master))

    def test_same_key_in_two_scopes_remains_distinct(self):
        self.root_export({'core.override': 'Root value'})
        self.refresh()
        self.assertEqual(loc.strings(self.master)['core.override'], 'Root value')
        self.assertEqual(loc.strings(self.scope)['core.override'], 'Conditional only')

    def test_case_twins_rejected(self):
        from unittest.mock import patch

        self.root_export({'x': 'y'})
        if (self.root / 'Content').exists():
            entries = list(self.root.iterdir())
            with patch.object(Path, 'iterdir', return_value=iter(entries + [self.root / 'Content'])):
                with self.assertRaisesRegex(ValueError, 'Ambiguous case-insensitive path'):
                    loc.ci_path(self.root, 'content')
        else:
            self.put(self.root / 'Content/translation/english.json', {'other': 'Other'})
            with self.assertRaisesRegex(ValueError, 'Ambiguous case-insensitive path'):
                self.refresh()

    def test_reference_case_and_extension(self):
        self.put(self.sub / 'mod.json', {'translations': ['Translation/English']})
        self.quiet(loc.check_references, self.root)

    def test_missing_reference_rejected(self):
        self.scope.unlink()
        with self.assertRaises(ValueError):
            self.quiet(loc.check_references, self.root)

    def test_other_language_reference_rejected(self):
        self.put(self.sub / 'mod.json', {'polish': {'translations': ['translation/missing.json']}})
        with self.assertRaises(ValueError):
            self.quiet(loc.check_references, self.root)

    def test_traversal_rejected(self):
        with self.assertRaises(ValueError):
            loc.ci_path(self.root, '../outside')


if __name__ == '__main__':
    unittest.main()
