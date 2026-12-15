# Trigger the Application CI manually

The `Application CI` workflow triggers only on `workflow_dispatch` and pull
requests to `main`. A push to a feature branch does not start a run.

## Repository owner steps

1. Open `https://github.com/Vibhor1127/BlackCoat-V2/actions/workflows/application-ci.yml`.
2. Select **Run workflow**.
3. Choose the branch `feat/m1-application-foundation`.
4. Start the run. No inputs are needed.
5. Wait for both jobs: `Backend validation` and `Frontend validation`.
6. Check that backend coverage is at least 85% and that both jobs pass.

## Command line alternative

With an authenticated GitHub CLI session that has Actions write permission:

```bash
gh workflow run application-ci.yml \
  --repo Vibhor1127/BlackCoat-V2 \
  --ref feat/m1-application-foundation
gh run list --repo Vibhor1127/BlackCoat-V2 \
  --workflow application-ci.yml --limit 5
```

Do not weaken a quality gate or change `main` to start CI.
