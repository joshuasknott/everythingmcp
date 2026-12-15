"""Check responsive setup, approval and the conversation demo on a selected browser."""
import argparse
import os
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]

TESTS=[
    'test_browser.Browser.test_preview_connections_are_synthetic_and_responsive',
    'test_browser.Browser.test_demo_shortcut_does_not_expand_after_setup',
    'test_browser.Browser.test_delegation_review_tool_cancellation_and_revocation',
    'test_connection_library.ConnectionLibrary.test_picker_navigation_profile_and_mobile_recovery',
    'test_connection_library.ConnectionLibrary.test_openapi_and_import_text',
    'test_api_builder.ApiBuilder.test_import_and_selection_with_secret',
    'test_events_browser.EventInboxBrowser.test_review_flag_refresh_key_revocation_and_removal',
    'test_marketing.MarketingBrowser.test_mobile_directory_switch_and_guide_navigation',
    'test_marketing.MarketingBrowser.test_directory_network_failure_leaves_account_and_agent_guide_links',
    'test_marketing.MarketingBrowser.test_directory_retry_restores_search_on_mobile',
    'test_marketing.MarketingBrowser.test_reflow',
    'test_marketing.MarketingBrowser.test_checkout_demo_review_and_return_to_original_client',
    'test_marketing.MarketingBrowser.test_mobile_demo_stop_restart_and_limited_sharing',
]

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('browser',choices=['chromium','webkit','firefox'])
    os.environ['HITCH_TEST_BROWSER']=parser.parse_args().browser
    suite=unittest.defaultTestLoader.loadTestsFromNames(TESTS)
    results=unittest.TextTestRunner(verbosity=2).run(suite)
    if not results.wasSuccessful() or results.skipped or results.testsRun!=len(TESTS):
        raise SystemExit(1)
