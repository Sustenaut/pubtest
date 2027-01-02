# Security

## Reporting a vulnerability

<!-- pubrules:begin report -->

Report it privately through GitHub: [report a vulnerability](https://github.com/Sustenaut/pubtest/security/advisories/new) (the repository's Security tab, "Report a vulnerability"). Please don't open a public issue for it.

Say which version is affected, how to reproduce it, and what an attacker could do.

<!-- pubrules:end report -->

## Supported versions

<!-- pubrules:begin versions -->

Releases are cut only from `main`, with pubrel. A fix is released as the next version of `pubtest`. Earlier versions get no separate fixes.

<!-- pubrules:end versions -->

## What pubtest protects against

Recordings are checked for secrets before they are kept or pushed, and
`record-branch` asks before it pushes. Breakages are made in a copy, never in your
source tree.

pubtest runs your tests, and a broken program really does run with your rights: a
test of a refusal may then do what was refused. The copy shares your `.venv`. Run
breakages where nothing can be lost, without credentials. `record-branch` runs the
branch's own code with the repository's secrets, so use it only on a branch you have
read. Secrets in a recording are found by their value or their look, and nothing
looks for personal data.

## What is checked

<!-- pubrules:begin checks -->

| CI checks | Pull request | Merge queue | Push to `main` |
|---|---|---|---|
| The tests pass (`make functional && npm audit --package-lock-only && npm test && shellcheck scripts/*.sh`), and the files pubrules manages are current | yes | yes | yes |
| The Python advisories for the locked dependencies | yes | yes | yes |
| OSV-Scanner: known vulnerabilities in the locked dependencies | yes | yes | yes |
| GitHub's review of the dependencies a change adds | yes | yes | no |
| SonarQube Cloud's scan, which on `main` only reports | yes | no | yes |

CI may skip a check that already passed on the same files. CI may also skip checks for a change to only `audit/`, `docs/`, the changelog, change notes and a release's records and version lines, where no code names what changed.

`ci.yml` has these jobs too:

- `release`, on a pull request, runs `pubrel check`, which holds that a change to the code records what it changes and that a release is signed and has the version its changes require. On a push to `main` it tags the version that was released, which it has the right to do.

The other workflows:

- `integrations.yml` runs on a pull request, in the merge queue and on a push to `main`.
- `wheel.yml` runs when a release is published and when a person starts it.

<!-- pubrules:end checks -->

## How a release is made

<!-- pubrules:begin releases -->

`pubrel prepare` makes a release's signed record and a pull request that carries it. The release is tagged once that is merged into `main`.

The release's record is signed with a key release.json lists for `schryer`. release.json names no security check to run as the release is cut. CI audits the locked dependencies before that, on every pull request.

`wheel.yml` builds the wheel from the release's tag and attaches it to the release on GitHub. It uploads the same file to PyPI by trusted publishing, so no PyPI token is stored.

What each release's record holds is in [CHANGELOG.md](https://github.com/Sustenaut/pubtest/blob/main/CHANGELOG.md).

<!-- pubrules:end releases -->
