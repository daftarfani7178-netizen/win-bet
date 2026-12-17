"""One read-only request per provider; print only sanitized diagnostics."""
import argparse
import getpass
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

PROVIDERS = {
    "football-data": ("https://api.football-data.org/v4/competitions", "X-Auth-Token", "FOOTBALL_DATA_TOKEN"),
    "api-football": ("https://v3.football.api-sports.io/status", "x-apisports-key", "API_FOOTBALL_KEY"),
}
QUOTA_HEADERS = ("X-Requests-Available-Minute", "X-RequestCounter-Reset",
                 "X-RequestsAvailable", "Retry-After", "x-ratelimit-requests-remaining",
                 "x-ratelimit-requests-limit", "x-ratelimit-remaining", "x-ratelimit-limit")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def quota(headers):
    out = {}
    for name in QUOTA_HEADERS:
        val = headers.get(name)
        if isinstance(val, str) and val.isascii() and val.isdecimal() and len(val) <= 12:
            out[name] = int(val)
    return out

def check(provider, key, opener=None):
    url, header, _ = PROVIDERS[provider]
    result = {"provider": provider, "ok": False}
    if not isinstance(key, str) or not key.strip() or any(c.isspace() for c in key):
        return dict(result, state="missing_or_invalid_key")
    opener = opener or build_opener(NoRedirect())
    try:
        req = Request(url, headers={header: key, "Accept": "application/json"})
        with opener.open(req, timeout=20) as response:
            result["http"] = response.status
            result["quota"] = quota(response.headers)
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            return dict(result, state="response_too_large")
        data = json.loads(raw)
        if not isinstance(data, dict):
            return dict(result, state="invalid_response")
        if provider == "football-data":
            valid = isinstance(data.get("competitions"), list) and not data.get("errorCode") and not data.get("error")
            if valid:
                result["competition_count"] = len(data["competitions"])
        else:
            valid = isinstance(data.get("response"), dict) and isinstance(data["response"].get("subscription"), dict) and not data.get("errors")
        result.update(ok=bool(valid), state="authorized" if valid else "provider_rejected_or_unexpected_response")
        return result
    except HTTPError as exc:
        return dict(result, http=exc.code, quota=quota(exc.headers or {}), state="http_error")
    except (URLError, OSError, ValueError, TypeError):
        return dict(result, state="network_or_invalid_response")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=PROVIDERS)
    args = parser.parse_args()
    key = os.environ.get(PROVIDERS[args.provider][2]) or getpass.getpass("API key (hidden): ")
    report = check(args.provider, key)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
