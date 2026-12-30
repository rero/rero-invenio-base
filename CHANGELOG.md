<!--
SPDX-FileCopyrightText: Fondation RERO+
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Changelog

<!-- version list -->

## v2.1.1 (2026-12-30)

### Bug Fixes

- **monitoring**: Check the role by its name
  ([`a2e036c`](https://github.com/rero/rero-invenio-base/commit/a2e036c74a3b9c083d52746440f06adca3fe24f8))

- **scheduler**: Skip late runs while beat is up
  ([`9cb9c67`](https://github.com/rero/rero-invenio-base/commit/9cb9c67291ab57155c633868462fb73c05924e18))

- **scheduler**: Skip the runs missed in a pause
  ([`f7c7fef`](https://github.com/rero/rero-invenio-base/commit/f7c7fef01a1a9a8fa3a69c78991d2f5e585db9a7))

- **scheduler**: Support Celery before 5.3
  ([`f372c55`](https://github.com/rero/rero-invenio-base/commit/f372c553d1aa97652e56423ca81db9b7e248e0d9))

### Build System

- **deps**: Ignore the unpatched bleach CVE
  ([`295ec9b`](https://github.com/rero/rero-invenio-base/commit/295ec9b20afd090de8d4f7779e044c0a0992f725))


## v2.1.0 (2026-12-23)

### Bug Fixes

- **cli**: Correct token scopes and exclusions
  ([`92d43cc`](https://github.com/rero/rero-invenio-base/commit/92d43ccd8af1c44d9e845fa49556249db1406041))

### Build System

- **deps**: Update dependencies
  ([`44f4082`](https://github.com/rero/rero-invenio-base/commit/44f40822624784af6f12e9e0db237f30d9c3c8c5))

- **deps**: Upgrade filelock
  ([`432859c`](https://github.com/rero/rero-invenio-base/commit/432859c799918f5a466bf58706c399537b1ff0dd))

### Features

- **cli**: Add a read only snapshot repository
  ([`003b16b`](https://github.com/rero/rero-invenio-base/commit/003b16b50a9b10c80dc6aee91fc59636bc9961b0))

- **cli**: Add the commands shared by the projects
  ([`ef7857f`](https://github.com/rero/rero-invenio-base/commit/ef7857fd8ccb2109de36a42a9ecdc687b5fc8fb4))

- **monitoring**: Add the shared monitoring
  ([`0c3b2b7`](https://github.com/rero/rero-invenio-base/commit/0c3b2b7a44ceae15679183dd0a5a933587ce1e64))

- **scheduler**: Add the database scheduler
  ([`f50823c`](https://github.com/rero/rero-invenio-base/commit/f50823c984ae690c4d9ed1d4b7a1fc29f2271ef9))

- **search**: Speed up index move and rebuild
  ([`4b18c2f`](https://github.com/rero/rero-invenio-base/commit/4b18c2f6cbd1b9ee01fef14048ca53b23c8b58c3))


## v2.0.0 (2026-11-17)

### Bug Fixes

- **cli**: Correct check_json output and exit code
  ([`d3b5888`](https://github.com/rero/rero-invenio-base/commit/d3b58888d355d6a4e09df18e6f200c402c2e71e9))

- **cli**: Correct check_json replace and paths
  ([`abb7f23`](https://github.com/rero/rero-invenio-base/commit/abb7f235f16fa5ffa1b3dd9c5e693ab4c358dd82))

- **export**: Pass the pid fetcher to serializers
  ([`b8c9e84`](https://github.com/rero/rero-invenio-base/commit/b8c9e8459a86b14f45fadf68b50e1c3524f48050))

- **search**: Fail safe on task and restore errors
  ([`ab89ee3`](https://github.com/rero/rero-invenio-base/commit/ab89ee35ac56e29aeef941e6c1bd04a5efe6cbb3))

- **search**: Make the index commands safer
  ([`d82eb22`](https://github.com/rero/rero-invenio-base/commit/d82eb227ff449ddf67fe878abd91ba9f1495ee8e))

### Build System

- Update dependencies
  ([`8bd8649`](https://github.com/rero/rero-invenio-base/commit/8bd86490f4386f250cbdaf4b1ea00ec62c0c6088))

- **deps**: Declare the direct imports
  ([`c3eb96f`](https://github.com/rero/rero-invenio-base/commit/c3eb96ff0c4e0e8c6360f17bf6e3ecdd88aeea9a))

### Chores

- Clear stale docs and dead config
  ([`66c0539`](https://github.com/rero/rero-invenio-base/commit/66c0539e35227de3155a26853ded281799de19d7))

### Continuous Integration

- Split dev and deploy tests
  ([`6439153`](https://github.com/rero/rero-invenio-base/commit/6439153fb5eaa40edfaef960942c169cb8d07fa0))

- Update github actions
  ([`b7e8561`](https://github.com/rero/rero-invenio-base/commit/b7e8561548f0f3df4dc5c436c345be2e31258661))

### Documentation

- **tasks**: Warn that run_on_worker runs any code
  ([`d5901dc`](https://github.com/rero/rero-invenio-base/commit/d5901dcd78b85c7b7c7a2a2c70e2e783a99a3ecc))

### Features

- **cli**: Move health and queue to the root
  ([`03243a5`](https://github.com/rero/rero-invenio-base/commit/03243a5bcc0c43f446b64a06409002170676daaa))

- **search**: Migrate from Elasticsearch 7 to OpenSearch 2
  ([`2ba9d1c`](https://github.com/rero/rero-invenio-base/commit/2ba9d1cd500271f5550d16963306706005c85621))

### Refactoring

- **search**: Drop the remaining es names
  ([`204b01f`](https://github.com/rero/rero-invenio-base/commit/204b01f1259da83752763a4e88dc4f29d044bc66))

- **search**: Reuse _do_reindex in reindex
  ([`ce27a76`](https://github.com/rero/rero-invenio-base/commit/ce27a76be3b271635429b005129b92d037210bc0))

### Testing

- **search**: Run snapshot policies on OpenSearch
  ([`831059c`](https://github.com/rero/rero-invenio-base/commit/831059c62a0078942887d263b1898c944d4a9d5c))

### Breaking Changes

- **cli**: `rero search health` and `rero search queue` become `rero health` and `rero queue`.

- **cli**: Check_json needs at least one path; pass `.` to check the current directory.


## v1.4.0 (2026-10-15)

### Bug Fixes

- **es**: Correct the index and snapshot commands
  ([`b685a3d`](https://github.com/rero/rero-invenio-base/commit/b685a3d14728fb8fc7c3e71e206b7da9ce10fcf2))

- **es**: Keep the source of an unwatched reindex
  ([`4d8863f`](https://github.com/rero/rero-invenio-base/commit/4d8863f111ba69ff2c1e000a63b87ea2b719538f))

- **es**: Reopen the indices when a restore fails
  ([`7ec19ee`](https://github.com/rero/rero-invenio-base/commit/7ec19eef5927172592e9a76adf63e5bd7e2737ff))

- **export**: Keep the wall clock of XLSX dates
  ([`eae425b`](https://github.com/rero/rero-invenio-base/commit/eae425ba0f99c95806e29f5c6e89dd5991a8f5fb))

- **tasks**: Run the worker code in one namespace
  ([`b89a9bb`](https://github.com/rero/rero-invenio-base/commit/b89a9bb1e93b1e0a414829c82946e54a62c86a77))

### Build System

- **deps**: Refresh the dependency lock
  ([`a4ce75f`](https://github.com/rero/rero-invenio-base/commit/a4ce75f7fd20900cc38c24f906109b192d9056f9))

- **deps**: Refresh the lock and audit exceptions
  ([`3f25017`](https://github.com/rero/rero-invenio-base/commit/3f250178bc60ed425183a5793821e1b78413fa9b))

- **deps**: Run python-semantic-release through uvx
  ([`ee82149`](https://github.com/rero/rero-invenio-base/commit/ee8214922e24afae7fbd00b70d1dd0f5df3b8ed2))

### Documentation

- Add Claude commit and review capabilities
  ([`4332780`](https://github.com/rero/rero-invenio-base/commit/43327802fbaacc7e1a5cd9813bc6439701c9e30f))

### Features

- **cli**: Add a queue pending command
  ([`9370ea0`](https://github.com/rero/rero-invenio-base/commit/9370ea0c456b84d61b8388f686465f49b0cd9f51))

- **es**: Name the snapshot that was created
  ([`5aba35a`](https://github.com/rero/rero-invenio-base/commit/5aba35a54f6cb99a45d44a0b06074e77bb2b1e0d))


## v1.3.0 (2026-08-27)

### Features

- **cli**: Add a batch command
  ([`fcbe3d9`](https://github.com/rero/rero-invenio-base/commit/fcbe3d95c868b16ce090014ed6fce6af4b04e020))


## v1.2.0 (2026-08-18)

### Chores

- Update dependencies
  ([`4588e29`](https://github.com/rero/rero-invenio-base/commit/4588e2967d57dc81559abf429600dcdcdb769a8d))

### Continuous Integration

- Bump actions to their latest releases
  ([`aa4e5a1`](https://github.com/rero/rero-invenio-base/commit/aa4e5a130b1af637041c24c8654f805b40a3ac5f))

### Documentation

- Keep only non-derivable rules in CLAUDE.md
  ([`5f0b6a8`](https://github.com/rero/rero-invenio-base/commit/5f0b6a8351882ffb9b0bcbcb850a4693af74f15d))

### Features

- **export**: Add streamed XLSX support
  ([`0482148`](https://github.com/rero/rero-invenio-base/commit/048214825a29bf3ebcc1e95f66154eef9981eca7))


## v1.1.2 (2026-07-09)

### Bug Fixes

- **es**: Refresh dest index before counting docs
  ([`f815e09`](https://github.com/rero/rero-invenio-base/commit/f815e092deeb33a2ced611d76ba4c0db413fde48))


## v1.1.1 (2026-07-06)

### Bug Fixes

- **es**: Use long-polling to watch reindex tasks
  ([`bb7547e`](https://github.com/rero/rero-invenio-base/commit/bb7547ef4c53306e565d88a5d885399d55b337a6))


## v1.1.0 (2026-06-22)

### Chores

- Drop Python 3.10/3.11, fix ruff UP017 and UP047
  ([`ba68ba4`](https://github.com/rero/rero-invenio-base/commit/ba68ba4fa15044c004eae95f446b8855ac1e8062))

- Update dependencies
  ([`bef4874`](https://github.com/rero/rero-invenio-base/commit/bef4874fdc07ead1b624335cd4b24b775a445a41))

### Code Style

- Replace verbose license headers with SPDX tags
  ([`f16d053`](https://github.com/rero/rero-invenio-base/commit/f16d053f9612690ffd2af9a20f5a9a8baf462cbb))

### Continuous Integration

- Add automatic release publication and repo automation
  ([`a8d6268`](https://github.com/rero/rero-invenio-base/commit/a8d6268d34ff5fb4998b8794960f811917940634))

### Features

- **es**: Improve Search CLI with new commands and safer index management
  ([`08242e6`](https://github.com/rero/rero-invenio-base/commit/08242e6cae72d2287c5cbba117e5600056bbc122))


## [v1.0.0](https://github.com/rero/rero-invenio-base/tree/v1.0.0) (2026-05-06)

[Full Changelog](https://github.com/rero/rero-invenio-base/compare/v0.3.3...v1.0.0)

**Breaking changes:**

* chore: update dependencies and Python 3.14 (by @PascalRepond)
  * Dropped Python <3.10 support

**Fixes:**

* fix(es): error handling in `update_mapping` (by @rerowep)

## [v0.3.3](https://github.com/rero/rero-invenio-base/tree/v0.3.3) (2025-08-05)

[Full Changelog](https://github.com/rero/rero-invenio-base/compare/v0.3.2...v0.3.3)

* chore: use uv_publish as a build system (by @PascalRepond)

## [v0.3.2](https://github.com/rero/rero-invenio-base/tree/v0.3.2) (2025-07-31)

[Full Changelog](https://github.com/rero/rero-invenio-base/compare/v0.3.1...v0.3.2)

**Changes:**

* feat(dev): add uv and ruff [#21](https://github.com/rero/rero-invenio-base/pull/21) (by @PascalRepond)
* chore(actions): pypi publish package use poetry [#20](https://github.com/rero/rero-invenio-base/pull/20) (by @PascalRepond)

## [v0.3.1](https://github.com/rero/rero-invenio-base/tree/v0.3.1) (2025-04-16)

[Full Changelog](https://github.com/rero/rero-invenio-base/compare/v0.3.0...v0.3.1)

**Changes:**

* dependencies: fix vulnerabilities [\#18](https://github.com/rero/rero-invenio-base/pull/18) (by @rerowep)
* dependencies: remove restrictive dependencies [\#17](https://github.com/rero/rero-invenio-base/pull/17) (by @rerowep)

## [v0.3.0](https://github.com/rero/rero-invenio-base/tree/v0.3.0) (2023-12-21)

[Full Changelog](https://github.com/rero/rero-invenio-base/compare/v0.2.1...v0.3.0)

**Changes:**

* dependencies: fix vulnerabilities [\#15](https://github.com/rero/rero-invenio-base/pull/15) (by @rerowep)

## [v0.2.1](https://github.com/rero/rero-invenio-base/tree/v0.2.1) (2023-05-10)

[Full Changelog](https://github.com/rero/rero-invenio-base/compare/v0.2.0...v0.2.1)

**Changes:**

* es: task cli [\#12](https://github.com/rero/rero-invenio-base/pull/12) (by @rerowep)

## [v0.2.0](https://github.com/rero/rero-invenio-base/tree/v0.2.0) (2023-01-31)

[Full Changelog](https://github.com/rero/rero-invenio-base/compare/v0.1.0...v0.2.0)

**Changes:**

* task: add a generic celery task [\#10](https://github.com/rero/rero-invenio-base/pull/10) (by @jma)

## [v0.1.0](https://github.com/rero/rero-invenio-base/tree/v0.1.0) (2022-09-02)

**Changes:**

* cli: adds snapshot lifecycle management commands [\#6](https://github.com/rero/rero-invenio-base/pull/6) (by @rerowep)
* modules: create `export` module [\#7](https://github.com/rero/rero-invenio-base/pull/7) (by @zannkukai)
* index: add reindex command [\#5](https://github.com/rero/rero-invenio-base/pull/5) (by @jma)
* cli: add snapshot commmand line interfaces [\#4](https://github.com/rero/rero-invenio-base/pull/4) (by @jma)
