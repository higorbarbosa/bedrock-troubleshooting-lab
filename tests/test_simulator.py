import unittest, threading, urllib.request, urllib.parse, urllib.error, tempfile, os
from unittest.mock import patch, Mock
from pathlib import Path
import simulate


class Local(unittest.TestCase):
    def test_offline_form(self):
        with tempfile.TemporaryDirectory() as d:
            start = os.getcwd()
            self.addCleanup(os.chdir, start)
            os.chdir(d)
            Path("tracelens.html").write_text("Offline test")
            with simulate.HTTPServer(("127.0.0.1", 0), simulate.Handler) as srv:
                t = threading.Thread(target=srv.serve_forever, daemon=True)
                t.start()
                with patch.object(
                    simulate.subprocess, "run", return_value=Mock(returncode=0)
                ) as run:
                    try:
                        url = "http://127.0.0.1:" + str(srv.server_port)

                        def request(path, token=None):
                            headers = {
                                "Host": "127.0.0.1:8773",
                                "Origin": simulate.origin,
                            }
                            payload = (
                                urllib.parse.urlencode(
                                    dict(mode="short", csrf=token)
                                ).encode()
                                if token
                                else None
                            )
                            return urllib.request.urlopen(
                                urllib.request.Request(url + path, payload, headers),
                                timeout=3,
                            ).read()

                        self.assertIn(b"Live simulator", request("/"))
                        with self.assertRaises(urllib.error.HTTPError):
                            request("/run", "invalid")
                        run.assert_not_called()
                        self.assertIn(b"Offline test", request("/run", simulate.token))
                        self.assertEqual(run.call_count, 2)
                    finally:
                        srv.shutdown()
