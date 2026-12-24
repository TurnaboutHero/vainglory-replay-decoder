"""The installed-wheel smoke must check physical containment and exact bytes."""
from pathlib import Path
import tempfile
import unittest

from tests.installed_package_smoke import check_installed_module


class InstalledModuleTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve(strict=True)
        self.environment = root / 'installed'
        self.environment.mkdir()
        self.module = self.environment / 'module.py'
        self.expected = b'# synthetic module\n'
        self.module.write_bytes(self.expected)
        self.outside = root / 'outside.py'
        self.outside.write_bytes(self.expected)

    def test_canonical_import_under_alternate_temp_spelling(self):
        nested = self.environment / 'nested'
        nested.mkdir()
        check_installed_module(nested / '..', self.module, self.expected)

    def test_lexical_prefix_cannot_escape_to_checkout_even_with_same_bytes(self):
        outside = self.environment / '..' / self.outside.name
        with self.assertRaises(AssertionError):
            check_installed_module(self.environment, outside, self.expected)

    def test_an_installed_module_must_match_the_exact_wheel(self):
        check_installed_module(self.environment, self.module, self.expected)
        with self.assertRaises(AssertionError):
            check_installed_module(self.environment, self.module, self.expected + b'pass\n')

    def test_resolve_directory_alias_but_reject_linked_external_module(self):
        alias = self.environment.parent / 'temporary-alias'
        linked = self.environment / 'linked.py'
        try:
            alias.symlink_to(self.environment, target_is_directory=True)
            linked.symlink_to(self.outside)
        except (OSError, NotImplementedError):
            self.skipTest('This account cannot create symlinks')
        check_installed_module(alias, self.module, self.expected)
        with self.assertRaises(AssertionError):
            check_installed_module(alias, alias / linked.name, self.expected)
