"""Pin the SDK, complete candidate catalog and previous independent measurement."""
import re

from previous_review import ASSESSMENT_SHA, REVIEW_COMMIT, load_baseline


ACCEPTED, _ = load_baseline()
PREVIOUS_CASES = ACCEPTED["registeredCases"]
PREVIOUS_CATALOG_SHA = ACCEPTED["catalogSha256"]
SCOPE_SHA = "a8e066e63970dd0be734485d62a5932640894b8c0a42f47ac3eb67f784cbc7b9"
PRODUCT = "5d828c0dbe2f5e8c82c827a6790aa19073528c94"
SDK_SHA = "764661d39167a28088e5a9cf562a0475aaf10dcbf2695da786aaffe8b22ec292"
SDK_FILES = 185
CATALOG_SHA = "785eafa7199e5b9c323f63c610b14f9c28694f5f4b1980a57bd7dbc578baa57b"
REGISTERED_CASES = 1674
PREVIOUS_COMPARISON = {
    "decisionCommit": REVIEW_COMMIT, "runId": ACCEPTED["run"], "verified": ACCEPTED["verified"],
    "reportSha256": ACCEPTED["report"]["sha256"], "assessmentSha256": ASSESSMENT_SHA,
    "registeredCases": PREVIOUS_CASES, "familyGates": ACCEPTED["families"],
}


def check_seal():
    if not (re.fullmatch(r"[0-9a-f]{40}", PRODUCT)
            and all(re.fullmatch(r"[0-9a-f]{64}", value) for value in (SDK_SHA, CATALOG_SHA))
            and type(SDK_FILES) is int and SDK_FILES > 0
            and type(REGISTERED_CASES) is int and REGISTERED_CASES == PREVIOUS_CASES + 4 and PREVIOUS_CASES == 1670
            and ACCEPTED["verified"] == 124 and ACCEPTED["scopeSha256"] == SCOPE_SHA):
        raise ValueError("An approved SDK and complete candidate catalog are required for the measurement")
