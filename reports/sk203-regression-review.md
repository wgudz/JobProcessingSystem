# AI Job Processing Engineer: investigation report

## Issue

- Issue ID: `SK203-REGRESSION`

## Environment

- Session ID: `2a7f08617ebc43379e3e8ba8f96e179c`
- Provider: `OllamaProvider`
- Model: `qwen3:4b`
- Repository HEAD: `985c6596b120e9dbf8c643935a0011f694f00ee3`
- Skill: `job-pr-review`

## Verification scope

- Evidence count: `5`
- Build: `PASSED`
- CTest: `FAILED`
- Fix status: `not_verified`

- Tool call budget: `24`

### Analysis plan
### Evidence


### Plan history


### Executed flow

- EVID-001: `git_status` — `OK`
- EVID-002: `git_compare` — `OK`
- EVID-003: `run_cmake_build` — `OK`
- EVID-004: `run_ctest` — `COMMAND_FAILED`
- EVID-005: `git_status` — `OK`

## Facts

- Zakres PR: 6976775fd550c4a5ab1115b103460f51d432182b -> 985c6596b120e9dbf8c643935a0011f694f00ee3. [UNVERIFIABLE]
- git_status: OK (EVID-001).
- git_compare: OK (EVID-002).
- run_cmake_build: OK (EVID-003).
- run_ctest: COMMAND_FAILED (EVID-004).
- git_status: OK (EVID-005).

## Hypotheses

Nie uzyskano poprawnego raportu modelu.

## Proposed minimal change

Nie ustalono poprawki kodu na podstawie review.

## Test plan

Zweryfikowany status CTest: failed

## Risks

- Full CTest failed for the reviewed head (EVID-004).

## Final result

- Status: `BLOCKED`
- Reason: `invalid_pr_report`

Recommendation: changes_requested

Odpowiedź modelu nie spełnia kontraktu PR review.