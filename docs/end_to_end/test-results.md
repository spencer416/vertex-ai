# Component test results (demo)

Run by impersonation from the admin account. `sa-ci-launch` plays GitHub Actions + WIF. Stand-in people: user-alice (ds1), user-bob (ds2), user-alan (ds3).

| Component | Passed | Total | Details |
|---|---|---|---|
| Feature Store (offline) | 15 | 15 | [feature_store/test-results.md](feature_store/test-results.md) |
| Experiments | 9 | 9 | [experiments/test-results.md](experiments/test-results.md) |
| Model Registry | 14 | 15 | [model_registry/test-results.md](model_registry/test-results.md) |
| Model Endpoints | 9 | 10 | [model_endpoints/test-results.md](model_endpoints/test-results.md) |
| Revocation (removal from groups) | 14 | 17 | [revocation/test-results.md](revocation/test-results.md) |

Notebooks: not part of the demo (design only, see `notebooks/`).
Revocation tests: `tests/revocation/` (direct binding removal stands in for AD group removal).
