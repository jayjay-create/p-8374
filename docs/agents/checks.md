---
runner: make
all: check
---

<!-- devloop: 0.242.0 508737215 -->
# Checks

| Class | Per-file | Whole | Files | Duration | Blocking | Status |
|---|---|---|---|---|---|---|
| format | fmt-file | fmt | *.py,haushalt/page/* | <1s | yes | filled |
| lint | lint-file | lint | *.py,haushalt/page/* | <1s | yes | filled |
| types | - | types | *.py | <1s | yes | filled |
| unit | test-file | test-unit | tests/unit/test_*.py | <1s | yes | filled |
| integration | - | test-integration | - | 3s | yes | filled |
| end-to-end | - | test-e2e | - | 10s | yes | filled |
| secrets | - | scan-secrets | - | <1s | yes | filled |
| dependencies | - | scan-deps | - | 1s | no | filled |
| code-security | - | scan-code | - | 3s | no | filled |

## Running a single test

make test-one NAME=<test name>

## What these checks do not cover

- The Swift helper is neither formatted, linted nor type-checked, and GitHub
  does not run its tests. Its test against real Reminders runs on the Mac and
  only when asked for.
- `types` reads the Python code only.
- `secrets` scans the git history, not files git does not track yet.
- `dependencies` and `code-security` depend on outside services, so they do not
  block and GitHub does not run them.

## Services that must be running

make services-up
