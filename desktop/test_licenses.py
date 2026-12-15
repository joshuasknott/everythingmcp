"""Run with desktop build requirements installed via python -m unittest desktop.test_licenses."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from packaging.requirements import Requirement
from scripts.license_inventory import dependencies, inventory


class DesktopNotices(unittest.TestCase):
    def test_requested_extras_reach_native_dependency(self):
        actual = [(name, version, files) for name, version, _, files in inventory() if name == 'psycopg-binary']
        self.assertEqual(len(actual), 1)
        self.assertTrue(actual[0][2], 'Expected the native package licence file')

    def test_extra_requested_after_initial_resolution(self):
        deps = {
            'database': ['codec[binary]; extra == "native"', 'test-only; extra == "test"'],
            'codec': ['native-dll; extra == "binary"'],
            'native-dll': ['database[native]'],
        }
        roots = [Requirement('database[native]'), Requirement('database')]
        with patch('scripts.license_inventory.metadata.distribution',
                   side_effect=lambda name: SimpleNamespace(requires=deps[name])):
            self.assertEqual([name for name, _ in dependencies(roots)], ['database', 'codec', 'native-dll'])
