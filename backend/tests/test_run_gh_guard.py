"""The gh comparison lets a model run commands with a real login. It must only read one repo."""
import shlex

import pytest

from eval.run_gh import allowed


@pytest.mark.parametrize("cmd", [
    "git log -5 --format='%h %s' -- homeassistant/core.py",
    "gh pr view 12 --json author,reviews --jq .author.login",
    "gh pr list --state merged --search 'sort:updated-desc' --limit 5",
    "gh api repos/home-assistant/core/pulls/12/reviews --jq .[].user.login",
    "gh api search/issues?q=repo:home-assistant/core+is:pr",
])
def test_reads_are_allowed(cmd):
    assert allowed(shlex.split(cmd)) is None


@pytest.mark.parametrize("cmd", [
    "rm -rf .", "git push origin dev", "git -c core.pager=x log", "git log --output=x", "git grep -Oless x",
    "gh pr merge 12", "gh auth token", "gh pr view 12 --web", "gh pr list -R other/private",
    "gh pr list --repo=other/private", "gh api user", "gh api repos/other/private",
    "gh api repos/home-assistant/core/../../other/private", "gh api -X DELETE repos/home-assistant/core",
    "gh api repos/home-assistant/core/issues -f title=x", "gh api graphql -f query=x",
    "gh pr view 1 --jq env.GH_TOKEN", "gh api search/issues?q=repo:other/private", "git log | head",
    "gh api repos/home-assistant/core -XDELETE", "gh api repos/home-assistant/core --method=DELETE",
])
def test_everything_else_is_refused(cmd):
    assert allowed(shlex.split(cmd))
