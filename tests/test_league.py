"""Exercise the read-only league boundary without contacting a server."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from requests import Session

from OSCRUI.apiclient import OSCRApiClient
from OSCRUI.leagueconnector import OSCRLeagueConnector


class LeagueAccessTest(TestCase):
    def setUp(self):
        self.client = OSCRApiClient('https://league.invalid', Path('.'))
        self.send = self.enterContext(patch.object(Session, 'send'))

    def test_upload_is_unavailable_and_transport_rejects_writes(self):
        self.assertFalse(hasattr(OSCRLeagueConnector, 'upload_callback'))
        self.assertFalse(hasattr(OSCRLeagueConnector, 'upload'))
        self.assertFalse(hasattr(self.client, 'upload_combatlog'))
        for method in ('POST', 'PUT', 'PATCH', 'DELETE', 'GET'):
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, 'read-only'):
                self.client._session.request(method, self.client.backend_url, data=b'private log')
        with self.assertRaisesRegex(ValueError, 'read-only'):
            self.client._session.post(self.client.backend_url)
        self.send.assert_not_called()

    def test_standings_and_downloads_still_work(self):
        self.send.return_value.json.return_value = {'results': []}
        self.send.return_value.content = b'public log'
        self.assertEqual(self.client.variants(), [])
        self.assertEqual(self.client.ladders('Default'), [])
        self.assertEqual(self.client.ladder_entries(1, player_filter='Pilot'), [])
        self.assertEqual(self.client.download_combatlog(42), b'public log')
        self.assertEqual(self.send.call_count, 4)
        for call in self.send.call_args_list:
            request = call.args[0]
            self.assertEqual(request.method, 'GET')
            self.assertIsNone(request.body)
