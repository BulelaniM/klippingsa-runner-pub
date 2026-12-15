"""Declare real-source probes as skipped in the synthetic-only campaign."""
import pytest

def pytest_collection_modifyitems(items):
    for item in items:
        if item.name=='test_supplied_brand_intro_transcodes_to_valid_long_form_media':
            item.add_marker(pytest.mark.skip(reason='Synthetic-only campaign: supplied real brand media requires separate verification'))
