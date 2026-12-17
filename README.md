# WinBet

Independent football analytics project for mobile and web. Public source, private runtime credentials. No connection to DAFTAR-MARKAZI.

## Repository status
The baseline model, historical importer, walk-forward evaluation, Football-Data feed client, provider connectivity checker and their initial tests are committed. The full web/Android/server activation archive is not yet imported. Do not treat this partial repository as the complete application or a production service.

## Local provider checks
Python 3.12 recommended. No GitHub Secret is required for interactive local use. Run these from the repository root:

```sh
python -m unittest discover -s tests -p 'test_*.py'
python -m engine.provider_check football-data
python -m engine.provider_check api-football
```

Enter the key at the hidden terminal prompt, or supply it through a private environment. Never commit keys, account databases, raw API payloads, or licensed artwork. Rotate any exposed key. A check reports HTTP status and numeric quota fields only. It does not prove data redistribution rights or that a subscription covers all endpoints.

After checking the provider terms and permissions, a single authorized local data sync can be started with:

```sh
python -m engine.feed --authorized --prompt
```

If the provider reports 429, stop until the quota resets. Do not start several workers with the same credential. The local SQLite cache is excluded from Git. Live connectivity, full Android build, public hosting and Dots access have not been verified.
