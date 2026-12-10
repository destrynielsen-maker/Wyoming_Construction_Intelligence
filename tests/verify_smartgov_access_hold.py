"""Check the production ledger in a temporary directory with source access blocked."""

import csv
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

from wyoming_permits import pipeline
from wyoming_permits.collectors import COLLECTORS, TETON_COUNTY_WY, TOWN_OF_JACKSON
from wyoming_permits.collectors.laramie_county import LaramieCountyCollector
from wyoming_permits.collectors.laramie_county_current import LaramieCountyCurrentCollector
from wyoming_permits.storage import load_permits


def rss(folder):
    return {
        path.name: {item.findtext('guid'): item.findtext('pubDate')
                    for item in ElementTree.parse(path).findall('./channel/item')}
        for path in folder.glob('*.xml')
    }


def dates(rows):
    result = {(row['jurisdiction'], row['permit_number']): row['issued_date'] for row in rows}
    assert len(result) == len(rows)
    return result


def verify():
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        for folder in ('data', 'public'):
            shutil.copytree(folder, root / folder)
        history = root / 'data' / 'permits.json'
        published = root / 'public' / 'data'
        prior_history = {key: permit.to_dict() for key, permit in load_permits(history).items()}
        prior_public = dates(json.loads((published / 'permits.json').read_text(encoding='utf-8'))['permits'])
        prior_health = {item['source']: item for item in json.loads(
            (published / 'sources.json').read_text(encoding='utf-8'))['sources']}
        before_feeds = rss(root / 'public' / 'feeds')
        county = next(collector for collector in COLLECTORS if isinstance(collector, LaramieCountyCurrentCollector))
        held = [TOWN_OF_JACKSON, TETON_COUNTY_WY, county]
        with patch.object(pipeline, 'COLLECTORS', held), patch(
            'wyoming_permits.collectors.smartgov_issued.subprocess.run',
        ) as browser, patch.object(
            LaramieCountyCollector, 'collect',
        ) as monthly:
            result = pipeline.run(root)
        browser.assert_not_called()
        monthly.assert_not_called()
        assert {key: permit.to_dict() for key, permit in load_permits(history).items()} == prior_history
        assert dates(json.loads((published / 'permits.json').read_text(encoding='utf-8'))['permits']) == prior_public
        with (published / 'permits.csv').open(newline='', encoding='utf-8') as stream:
            assert dates(list(csv.DictReader(stream))) == prior_public
        assert rss(root / 'public' / 'feeds') == before_feeds and len(before_feeds) == 5
        for health in result['sources']:
            issuer = health['source']
            assert health['status'] == 'degraded' and health['cached_qualifying_records'] > 0
            assert health['last_success_at'] == prior_health[issuer]['last_success_at']
            assert 'Automated SmartGov collection paused' in health['note']
            assert health['last_attempt_at'] == prior_health[issuer]['last_attempt_at']
            assert 'Previously verified permits remain available' in health['note']
            print(issuer, health['cached_qualifying_records'], health['last_success_at'])
        print(f'Preserved {len(prior_history)} history records, {len(prior_public)} public permits and five RSS feeds.')


if __name__ == '__main__':
    verify()
