from __future__ import annotations

from jobwatch_intake.domain.trajectory import ActualCall, ExpectedCall, score_case

SEARCH = "jobwatch_search_jobs"


def _score(expected_args, actual_args, expected_jobs=None, actual_jobs=None):
    return score_case(
        [ExpectedCall(SEARCH, expected_args, expected_jobs)],
        [ActualCall(SEARCH, actual_args, actual_jobs)],
    )


def test_word_order_case_and_empty_arguments_do_not_matter():
    score = _score(
        {"query": "sql python", "location": "Tampere"},
        {"query": "Python SQL", "location": "tampere", "language": None, "limit": 5},
    )
    assert (score.tools_ok, score.filters_ok) == (True, True)


def test_a_missing_or_extra_filter_fails():
    assert _score({"query": "x", "location": "Oulu"}, {"query": "x"}).filters_ok is False
    assert _score({"query": "x"}, {"query": "x", "language": "fi"}).filters_ok is False


def test_the_returned_postings_are_checked():
    score = _score({"query": "x"}, {"query": "x"}, frozenset({"a"}), frozenset({"a", "b"}))
    assert score.filters_ok is False


def test_a_wrong_tool_fails_tools_and_filters():
    score = score_case([ExpectedCall(SEARCH, {})], [ActualCall("jobwatch_get_job", {})])
    assert (score.tools_ok, score.filters_ok) == (False, False)


def test_a_case_without_tools_has_no_filter_score():
    assert score_case([], []).filters_ok is None
    assert score_case([], [ActualCall(SEARCH, {})]).tools_ok is False


def test_reads_may_come_in_any_order_but_not_after_the_write():
    job, profile, save = (
        "jobwatch_get_job",
        "jobwatch_get_profile",
        "jobwatch_save_draft",
    )
    expected = [ExpectedCall(name, {}) for name in (job, profile, save)]
    assert score_case(expected, [ActualCall(name, {}) for name in (profile, job, save)]).tools_ok
    assert not score_case(expected, [ActualCall(name, {}) for name in (job, save, profile)]).tools_ok
