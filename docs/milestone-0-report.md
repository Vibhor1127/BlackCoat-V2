# Milestone 0 environment validation evidence

## Outcome

Remote repository development and GitHub-hosted CI were verified through an intentional pass-fail-fix-pass cycle on `chore/m0-environment-validation`.

| Event | Commit | Run | Job | Result |
|---|---|---:|---:|---|
| Baseline | `d8c6fc8dd8e1a53d9c1c60d4c44dfaf50d40322f` | `48531903140` | `149101205392` | 16/16 passed |
| Controlled regression | `d85791cbaaed73263da70a14b6753b6638b74c4b` | `48532444979` | `149103050327` | 15 passed, 1 failed |
| Correction | `6c7b40dd06023a69adcdece3e26de072acc2a0a3` | `48532825075` | `149104369014` | 16/16 passed |

The controlled failure emitted `Section 007` instead of `Section 7`. The correction restored integer normalisation. The final run used Python 3.12.16 on Ubuntu 24.04 and completed in approximately 10 seconds.

## Workflow security

- `contents: read` only.
- Five-minute timeout.
- `persist-credentials: false`.
- No secrets, external API calls, deployment or privileged runner.
- Checkout pinned to `actions/checkout` v7.0.1 (`3d3c42e5aac5ba805825da76410c181273ba90b1`).
- Python setup pinned to `actions/setup-python` v7.1.0 (`6d4fd22b20465ccc0f7354476588e8df7c9ca0e0`).
- Both action manifests declare Node 24.

## Limitations

Repository writes and Actions execution are verified. No local shell, browser, container or database execution is available through the connected repository interface. Application verification therefore depends on committed CI. No deployment was attempted.
