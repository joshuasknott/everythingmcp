"""The public guide may list reviewed static capabilities, never installation data."""
import json
from unittest import TestCase
from unittest.mock import patch
import re

from scripts import site_catalogue as public


class SiteCatalogue(TestCase):
    def test_static_guide_and_product_metadata_stay_in_sync(self):
        with patch('everythingmcp.clients.discover',side_effect=AssertionError), \
             patch('everythingmcp.clients.installed_agents',side_effect=AssertionError), \
             patch('socket.create_connection',side_effect=AssertionError), \
             patch('subprocess.Popen',side_effect=AssertionError):
            expected = public.render()
        self.assertEqual(public.OUTPUT.read_text(encoding='utf-8'),expected,
                         'Regenerate the public descriptions with python scripts/site_catalogue.py')
        rows = json.loads(expected)
        self.assertEqual({row['group'] for row in rows},{'app','agent','account','recipe','tool'})
        self.assertEqual(len({(row['name'],row['mode']) for row in rows}),len(rows))
        sections = set(re.findall(r'id="([^"]+)"',(public.SITE/'docs/index.html').read_text(encoding='utf-8')))
        for row in rows:
            self.assertFalse(set(row)-{'group','mode','name','note','keywords','icon','guide'})
            self.assertIn(row['guide'],sections)
            self.assertTrue(row['name'].strip() and row['mode'].strip() and row['note'].strip())
            if 'icon' in row:
                self.assertRegex(row['icon'],r'^[a-z0-9-]+$')
                self.assertTrue((public.SITE/'assets'/(row['icon']+'.svg')).is_file())
