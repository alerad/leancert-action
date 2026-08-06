# LeanCert verification action

`alerad/leancert-action` independently kernel-checks exported LeanCert projects
in GitHub Actions. It is a deliberately thin wrapper around the audited
`leancert verify` command: the Action does not rerun numerical search, inspect
proof certificates itself, or assign a trust class.

## Usage

```yaml
name: Verify exported proofs

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: alerad/leancert-action@v1
        with:
          proof-directory: exported_proofs
          require-trust: kernel
```

The Action writes `.leancert/verification-report.json`, uploads it as
`leancert-verification-report`, and adds a compact table to the workflow job
summary. The JSON follows `leancert-verification-report/1` when the verifier
runs successfully. Action bootstrap or protocol failures use
`leancert-action-error/1` so infrastructure failures cannot be mistaken for a
verification result.

## Inputs

| Input | Default | Meaning |
| --- | --- | --- |
| `proof-directory` | `exported_proofs` | Exported project or directory searched recursively |
| `require-trust` | `kernel` | Required theorem trust class |
| `timeout` | `900` | Per-project kernel-check timeout in seconds |
| `fail-fast` | `false` | Stop after the first failed artifact |
| `report-path` | `.leancert/verification-report.json` | Workspace-relative JSON report path |
| `upload-report` | `true` | Upload the report even when verification fails |
| `report-name` | `leancert-verification-report` | Uploaded artifact name |
| `python-version` | `3.11` | Python used by the pinned verifier |
| `environment-availability` | `auto` | Prefer, require, or bypass downloadable environments (`auto`, `required`, `local`) |
| `environment-libraries` | LeanCert and shared libraries | Comma-separated environment libraries used for exact replay |

Outputs are `verified`, `verified-count`, `artifact-count`, `exit-code`,
`report-path`, and `sdk-revision`. Exit codes retain the SDK contract:

| Code | Meaning |
| --- | --- |
| `0` | Every discovered artifact independently kernel-checked |
| `1` | Lean rejected at least one exported theorem |
| `2` | An artifact or Action input was malformed |
| `3` | Verification infrastructure or the report protocol failed |
| `4` | A kernel check exceeded its resource limit |

## Trust and security boundary

- The SDK is installed from immutable revision
  `9dac5801c3013b5ee29dd5ce6b4b97d284e98fe7` (the released
  LeanCert Python 2.0.0 commit).
- Lean Runtime 2 opens the artifact's exact environment. It may download that
  environment from the configured library or reproduce it from source when
  `environment-availability` permits fallback.
- Third-party Actions and the Elan bootstrap source are pinned to full commit
  hashes. Each exported project selects its own pinned Lean toolchain.
- The Action requests no token permissions and does not post comments, mutate
  pull requests, or publish releases.
- Exported projects contain Lean/Lake build inputs. Run this Action with a
  read-only token and no secrets when verifying untrusted pull requests.
- Do **not** invoke it from `pull_request_target` on untrusted contributions.
- A green result means the fixed exported theorem was kernel-checked under its
  pinned Lean environment and declared `kernel` trust. It does not certify the
  Python process that originally searched for the certificate.

## Development

The wrapper has no runtime dependency beyond the pinned SDK installed by the
Action. Its contract tests use only the Python standard library:

```bash
python -m unittest discover -s tests -v
```

## License

The Action wrapper is licensed under the Apache License, Version 2.0. This
license does not grant rights to the separately distributed LeanCert Python
SDK installed or invoked by the Action; consult that project's license before
using it.
