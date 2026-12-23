"""Closing keyword references in PR bodies and commit messages."""

import pytest

from graphsight_memory.github_graph import _closes_refs

REPO = "Kcodess2807/graphsight"
KEYWORDS = [
    "fix",
    "fixes",
    "fixed",
    "close",
    "closes",
    "closed",
    "resolve",
    "resolves",
    "resolved",
]


@pytest.mark.parametrize("keyword", KEYWORDS)
def test_closing_keyword_with_optional_colon(keyword):
    assert _closes_refs(f"{keyword} #12", REPO) == {12}
    assert _closes_refs(f"{keyword}: #12", REPO) == {12}
    assert _closes_refs(f"{keyword.capitalize()}: #12", REPO) == {12}


@pytest.mark.parametrize(
    "text",
    [
        "Fixes Kcodess2807/graphsight#12",
        "Fixes: Kcodess2807/graphsight#12",
        "Fixes https://github.com/Kcodess2807/graphsight/issues/12",
        "Fixes: https://github.com/Kcodess2807/graphsight/issues/12",
    ],
)
def test_qualified_closing_reference_in_this_repo(text):
    assert _closes_refs(text, REPO) == {12}


@pytest.mark.parametrize(
    "text",
    [
        "Fixes other/project#12",
        "Fixes: other/project#12",
        "Fixes https://github.com/other/project/issues/12",
        "Fixes: https://github.com/other/project/issues/12",
    ],
)
def test_qualified_closing_reference_in_other_repo_is_ignored(text):
    assert _closes_refs(text, REPO) == set()
