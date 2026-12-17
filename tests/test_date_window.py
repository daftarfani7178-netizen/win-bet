import unittest
from unittest.mock import patch, MagicMock
from urllib.parse import urlsplit, parse_qs
from engine import feed

class DateWindowTests(unittest.TestCase):
    def test_inclusive_internal_window_maps_to_exclusive_api_end(self):
        response=MagicMock()
        response.__enter__.return_value=response
        response.headers={}
        response.read.return_value=b'{"matches":[]}'
        with patch.object(feed,'_next_request',0),patch.object(feed.time,'sleep'),patch.object(feed,'urlopen',return_value=response) as url:
            feed.fetch('2025-01-02','2025-01-02','test-only')
            self.assertEqual(parse_qs(urlsplit(url.call_args.args[0].full_url).query),{'dateFrom':['2025-01-02'],'dateTo':['2025-01-03']})
