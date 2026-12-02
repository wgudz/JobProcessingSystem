# AI Job Processing Engineer: investigation report

## Issue

- Issue ID: `SK203-MISSING`

## Environment

- Session ID: `dedc718397314228ad5cc5d78c37ba01`
- Provider: `OllamaProvider`
- Model: `qwen3:4b`
- Repository HEAD: `170a4e01efb44fa8df0da39f857207051041d90f`
- Skill: `job-pr-review`

## Verification scope

- Evidence count: `2`
- Build: `NOT_RUN`
- CTest: `NOT_RUN`
- Fix status: `not_verified`

- Tool call budget: `24`

### Analysis plan
### Evidence


### Plan history


### Executed flow

- EVID-001: `git_status` — `OK`
- EVID-002: `git_compare` — `OK`

## Facts

- Zakres PR: f0e10f33f510c94e284cc3768a559fb7e544d02d -> 170a4e01efb44fa8df0da39f857207051041d90f. [UNVERIFIABLE]
- git_status: OK (EVID-001).
- git_compare: OK (EVID-002).

## Hypotheses

Nie uzyskano poprawnego raportu modelu.

## Proposed minimal change

Nie ustalono poprawki kodu na podstawie review.

## Test plan

Zweryfikowany status CTest: not_run

## Risks

- Verified full CTest result is missing.

## Final result

- Status: `BLOCKED`
- Reason: `invalid_pr_report`

Recommendation: insufficient_evidence

Odpowiedź modelu nie spełnia kontraktu PR review.