"""The independent tests that the approved removal of legacy migration support supersedes.

    uv run --locked python -m tests.superseded

Agent Room has not been deployed, so V1 no longer upgrades the experimental schemas 1 to 3: it
refuses such a database and leaves it as it was (ARCHITECTURE §7, M1_REMEDIATION_3.md §3). The
auditor's files are kept exactly as written, so the tests in them that build a legacy database and
expect it to be upgraded cannot pass any more. They are named here, once, with what replaces each.

Run as a program, this runs the three independent suites unchanged and exits 0 only if the tests
that do not pass are exactly the ones named here: nothing else fails, and nothing named here is
passing by accident. tests/remediation_mutations.py uses the same list, so that a test that cannot
pass is never counted as having noticed a mutation.
"""
import logging
import sys
import unittest

R3 = "tests.remediation3_m1.Incompatible."
# test id -> the test in tests/remediation3_m1.py that covers the same database under the new contract
SUPERSEDED = {
    # M1_REVERIFICATION.md (tests/reverification_m1.py): a schema-1 database was upgraded in place
    "tests.reverification_m1.Recheck.test_r11_upgrade_path": R3 + "test_the_databases_of_the_superseded_tests_are_refused_untouched",
    "tests.reverification_m1.Recheck.test_r15_upgrade_metadata": R3 + "test_the_databases_of_the_superseded_tests_are_refused_untouched",
    # M1_REVERIFICATION_2.md (tests/audit_m1_round2.py, class Upgrade): every test opens a schema-1 or -2 database
    "tests.audit_m1_round2.Upgrade.test_q08_literal_query_must_not_turn_into_another_allow":
        R3 + "test_the_databases_of_the_superseded_tests_are_refused_untouched",
    "tests.audit_m1_round2.Upgrade.test_q09_already_recovered_by_schema_two":
        R3 + "test_the_databases_of_the_superseded_tests_are_refused_untouched",
    "tests.audit_m1_round2.Upgrade.test_q10_clean_structured_subject_before_free_text":
        R3 + "test_the_databases_of_the_superseded_tests_are_refused_untouched",
    "tests.audit_m1_round2.Upgrade.test_q11_check_the_final_migrated_path":
        R3 + "test_the_databases_of_the_superseded_tests_are_refused_untouched",
    "tests.audit_m1_round2.Upgrade.test_q12_interrupted_checkpoint": R3 + "test_a_refusal_changes_no_file_even_when_the_log_holds_pages",
    "tests.audit_m1_round2.Upgrade.test_q12_busy_checkpoint": R3 + "test_a_refusal_changes_no_file_even_when_the_log_holds_pages",
    "tests.audit_m1_round2.Upgrade.test_c05_normal_upgrade": R3 + "test_every_experimental_schema_is_refused_and_left_as_it_was",
    "tests.audit_m1_round2.Upgrade.test_c06_direct_upgrade_preserves_stop_reservation":
        R3 + "test_the_databases_of_the_superseded_tests_are_refused_untouched",
}
INDEPENDENT = ("tests.audit_m1", "tests.reverification_m1", "tests.audit_m1_round2")


def not_passing(suite):
    """(tests run, ids of the tests that failed or raised) for one suite, loaded by name."""
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromName(suite).run(result)
    return result.testsRun, sorted({case.id() for case, _ in result.failures + result.errors})


if __name__ == "__main__":
    logging.getLogger().addHandler(logging.NullHandler())  # the suites inject faults; their log lines are not this program's output
    ok = True
    for suite in INDEPENDENT:
        ran, failed = not_passing(suite)
        expected = sorted(name for name in SUPERSEDED if name.startswith(suite + "."))
        ok = ok and failed == expected
        print(f"{suite}: {ran} run, {ran - len(failed)} passed, {len(failed)} superseded"
              + ("" if failed == expected else f"  UNEXPECTED: {sorted(set(failed) ^ set(expected))}"))
        for name in failed:
            print("  superseded" if name in SUPERSEDED else "  FAILED", name)
    sys.exit(0 if ok else 1)
