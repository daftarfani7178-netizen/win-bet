import io
import json
import unittest
from urllib.error import HTTPError, URLError
from engine.provider_check import check

class Response(io.BytesIO):
    status = 200
    headers = {"X-RequestCounter-Reset": "42", "Retry-After": "not numeric"}
    def __init__(self, payload):
        super().__init__(json.dumps(payload).encode())

class Opener:
    def __init__(self, payload=None, error=None):
        self.payload, self.error, self.calls = payload, error, []
    def open(self, req, timeout):
        self.calls.append(req)
        if self.error:
            raise self.error
        return Response(self.payload)

class ProviderCheckTests(unittest.TestCase):
    def test_football_data(self):
        op = Opener({"competitions": [{}]})
        r = check("football-data", "test-token", op)
        self.assertTrue(r["ok"])
        self.assertEqual(r["competition_count"], 1)
        self.assertEqual(r["quota"], {"X-RequestCounter-Reset": 42})
        self.assertEqual(op.calls[0].get_header("X-auth-token"), "test-token")
        self.assertNotIn("test-token", json.dumps(r))
    def test_api_football(self):
        op = Opener({"response": {"subscription": {}}, "errors": []})
        self.assertTrue(check("api-football", "fake-key", op)["ok"])
        self.assertEqual(op.calls[0].get_header("X-apisports-key"), "fake-key")
    def test_provider_rejection(self):
        op = Opener({"errors": {"token": "test-token"}, "response": {}})
        r = check("api-football", "test-token", op)
        self.assertFalse(r["ok"])
        self.assertNotIn("test-token", json.dumps(r))
    def test_429_no_retry(self):
        op = Opener(error=HTTPError("https://api.football-data.org", 429, "test-token", {"Retry-After":"60"}, None))
        r = check("football-data", "test-token", op)
        self.assertEqual(r["http"],429)
        self.assertEqual(r["quota"],{"Retry-After":60})
        self.assertEqual(len(op.calls),1)
    def test_network_failure(self):
        op = Opener(error=URLError("test-token"))
        self.assertEqual(check("football-data","test-token",op)["state"],"network_or_invalid_response")
    def test_missing_key(self):
        op = Opener({})
        self.assertFalse(check("football-data","",op)["ok"])
        self.assertEqual(len(op.calls),0)

if __name__ == "__main__":
    unittest.main()
