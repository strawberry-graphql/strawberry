import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from graphql import (
    FieldNode,
    InlineFragmentNode,
    IntValueNode,
    OperationDefinitionNode,
    parse,
)
from graphql.language import SelectionSetNode

SCRIPT = Path(__file__).parents[1] / ".github" / "scripts" / "triage_prs.py"
RECORDED_PR = Path(__file__).parent / "fixtures" / "triage_pull_request.json"
REPO = "strawberry-graphql/strawberry"

AUTHOR = {"__typename": "User", "login": "author"}
MAINTAINER = {"__typename": "User", "login": "maintainer"}
ADMIN = {"__typename": "User", "login": "admin"}
STRANGER = {"__typename": "User", "login": "stranger"}
CODERABBIT = {"__typename": "Bot", "login": "coderabbitai"}
ACTIONS = {"__typename": "Bot", "login": "github-actions"}

BODY = """\
## Which issue does this close?
Closes #1

## How did you run into this?
In my project

## What happens before and after?
docs only

## What did you check yourself, beyond the test suite?
I ran the example

## Which AI tools did you use, and for what?
none

## Do you use Strawberry at work or in a personal project?
Yes

## Before you submit

- [x] I read the whole diff, followed `AGENTS.md`, and will fix or answer every review comment.

## Summary by CodeRabbit
"""


def ago(**kwargs: float) -> str:
    return (datetime.now(UTC) - timedelta(**kwargs)).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_suite(
    name: str | None = "🔂 Unit tests",
    *,
    status: str = "COMPLETED",
    conclusion: str | None = "SUCCESS",
    required: str | None = None,
    coderabbit: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    def make_runs(run: str | None) -> dict[str, Any]:
        return {"nodes": [{"conclusion": run}] if run else []}

    return {
        "createdAt": created_at or ago(days=30),
        "status": status,
        "conclusion": conclusion,
        "workflowRun": {"workflow": {"name": name}} if name else None,
        "required": make_runs(required),
        "coderabbit": make_runs(coderabbit),
    }


GREEN = make_suite(required="SUCCESS")
RED = make_suite(conclusion="FAILURE", required="FAILURE")


def make_pr(
    number: int = 1,
    *,
    suites: list[dict[str, Any]] | None = None,
    pre_commit: str | None = "SUCCESS",
    labels: list[str] | None = None,
    threads: list[dict[str, Any]] | None = None,
    comments: list[dict[str, Any]] | None = None,
    events: list[dict[str, Any]] | None = None,
    reviews: list[dict[str, Any]] | None = None,
    answers: list[dict[str, Any]] | None = None,
    issues: list[int] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    commit = {
        "status": {"context": {"state": pre_commit}} if pre_commit else None,
        "checkSuites": {"nodes": [GREEN] if suites is None else suites},
    }

    return {
        "number": number,
        "state": "OPEN",
        "body": BODY,
        "createdAt": ago(days=30),
        "isDraft": False,
        "baseRefName": "main",
        "headRefOid": "head",
        "mergeable": "MERGEABLE",
        "author": AUTHOR,
        "labels": {"nodes": [{"name": label} for label in labels or []]},
        "closingIssuesReferences": {
            "nodes": [
                {"url": f"https://github.com/{REPO}/issues/{i}"} for i in issues or []
            ]
        },
        "latestOpinionatedReviews": {"nodes": reviews or []},
        "reviews": {"nodes": answers or []},
        "reviewThreads": {"nodes": threads or []},
        "comments": {"nodes": comments or []},
        "timelineItems": {"nodes": events or []},
        "commits": {"nodes": [{"commit": commit}]},
        **fields,
    }


def make_thread(
    *authors: dict[str, Any], days: float = 20, **fields: Any
) -> dict[str, Any]:
    nodes = [
        {
            "url": f"https://example.com/r{i}",
            "createdAt": ago(days=days),
            "author": author,
        }
        for i, author in enumerate(authors)
    ]

    return {
        "isResolved": False,
        "isOutdated": False,
        "comments": {"nodes": nodes},
        **fields,
    }


def make_label_event(
    name: str, *, actor: dict[str, Any] = ACTIONS, added: bool = True, **when: float
) -> dict[str, Any]:
    return {
        "__typename": "LabeledEvent" if added else "UnlabeledEvent",
        "createdAt": ago(**(when or {"days": 1})),
        "label": {"name": name},
        "actor": actor,
    }


def select(data: Any, selections: SelectionSetNode | None) -> Any:
    """Return only the fields that the query asks for, as GitHub does."""
    if selections is None or data is None:
        return data
    if isinstance(data, list):
        return [select(item, selections) for item in data]

    result: dict[str, Any] = {}
    for node in selections.selections:
        if isinstance(node, InlineFragmentNode):
            if data.get("__typename", "Commit") == node.type_condition.name.value:
                result |= select(data, node.selection_set)
        elif isinstance(node, FieldNode):
            name = (node.alias or node.name).value
            value = data[name] if name in data else data[node.name.value]
            limits = {
                argument.name.value: int(argument.value.value)
                for argument in node.arguments or []
                if isinstance(argument.value, IntValueNode)
            }
            if "first" in limits:
                value = {**value, "nodes": value["nodes"][: limits["first"]]}
            if "last" in limits:
                value = {**value, "nodes": value["nodes"][-limits["last"] :]}
            result[name] = select(value, node.selection_set)

    return result


class FakeGitHub:
    def __init__(self) -> None:
        self.prs: list[dict[str, Any]] = []
        self.template_dates = [ago(days=60)]
        self.reads: list[int] = []
        self.writes: list[tuple[str, ...]] = []
        self.on_read: Callable[[dict[str, Any]], dict[str, Any]] = lambda pr: pr

    def __call__(self, *args: str) -> Any:
        if args[0] == "graphql":
            text = next(a for a in args if a.startswith("query="))
            operation = parse(text.removeprefix("query=")).definitions[0]
            assert isinstance(operation, OperationDefinitionNode)
            fields = operation.selection_set
            number = next((a for a in args if a.startswith("number=")), None)
            if number:
                self.reads.append(int(number.removeprefix("number=")))
                pr = next(pr for pr in self.prs if pr["number"] == self.reads[-1])
                repository = {"pullRequest": self.on_read(pr)}
                return {"data": select({"repository": repository}, fields)}

            dates = [{"committedDate": date} for date in self.template_dates]
            repository = {
                "defaultBranchRef": {"target": {"history": {"nodes": dates}}},
                "pullRequests": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": self.prs,
                },
            }
            return [{"data": select({"repository": repository}, fields)}]

        if args[0].endswith("/permission"):
            login = args[0].split("/")[-2]
            return {
                "permission": {"maintainer": "write", "admin": "admin"}.get(
                    login, "read"
                )
            }

        self.writes.append(args)
        return {}

    @property
    def added(self) -> set[str]:
        return {
            arg.removeprefix("labels[]=")
            for args in self.writes
            for arg in args
            if arg.startswith("labels[]=")
        }

    @property
    def removed(self) -> set[str]:
        return {args[2].split("/")[-1] for args in self.writes if args[1] == "DELETE"}

    @property
    def bodies(self) -> list[str]:
        return [
            arg.removeprefix("body=")
            for args in self.writes
            for arg in args
            if arg.startswith("body=")
        ]

    @property
    def is_closed(self) -> bool:
        return any("state=closed" in args for args in self.writes)


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("triage_prs", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "triage_prs", module)
    spec.loader.exec_module(module)

    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    for name in (
        "PR_TRIAGE_CLOSE",
        "PR_TRIAGE_DRY_RUN",
        "PR_TRIAGE_SINCE",
        "GITHUB_STEP_SUMMARY",
    ):
        monkeypatch.delenv(name, raising=False)

    return module


@pytest.fixture
def github(script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(script, "gh", fake)

    return fake


@pytest.mark.parametrize(
    ("fields", "label"),
    [
        pytest.param({}, "ready-for-review", id="green"),
        pytest.param({"suites": [RED]}, "needs-author", id="ci-failed"),
        pytest.param({"pre_commit": "FAILURE"}, "needs-author", id="pre-commit-failed"),
        pytest.param({"mergeable": "CONFLICTING"}, "needs-author", id="conflict"),
        pytest.param({"suites": []}, "approve-ci", id="no-run"),
        pytest.param(
            {"suites": [make_suite(conclusion="ACTION_REQUIRED")]},
            "approve-ci",
            id="waits-for-approval",
        ),
        pytest.param(
            {"suites": [make_suite(conclusion="FAILURE")]}, "approve-ci", id="expired"
        ),
        pytest.param(
            {"suites": [make_suite(conclusion="CANCELLED", required="FAILURE")]},
            "approve-ci",
            id="cancelled",
        ),
        pytest.param({"pre_commit": "ERROR"}, "approve-ci", id="pre-commit-error"),
        pytest.param({"pre_commit": None}, "approve-ci", id="pre-commit-missing"),
        pytest.param(
            {"suites": [make_suite(status="IN_PROGRESS", conclusion=None)]},
            None,
            id="running",
        ),
        pytest.param({"pre_commit": "PENDING"}, None, id="pre-commit-running"),
        pytest.param(
            {
                "suites": [
                    RED,
                    make_suite(required="SUCCESS", created_at=ago(days=2)),
                    RED,
                ]
            },
            "ready-for-review",
            id="latest-run-counts",
        ),
    ],
)
def test_state_label_follows_ci_and_conflicts(
    script: ModuleType, github: FakeGitHub, fields: dict[str, Any], label: str | None
):
    github.prs = [make_pr(**fields)]

    script.main()

    assert github.added == ({label} if label else set())


@pytest.mark.parametrize(
    ("coderabbit", "hours", "label"),
    [
        (None, 23, set()),
        ("FAILURE", 23, set()),
        ("SUCCESS", 1, {"ready-for-review"}),
        (None, 25, {"ready-for-review"}),
    ],
)
def test_recent_push_waits_for_coderabbit(
    script: ModuleType,
    github: FakeGitHub,
    coderabbit: str | None,
    hours: float,
    label: set[str],
):
    recent = ago(hours=hours)
    github.prs = [
        make_pr(
            suites=[
                make_suite(required="SUCCESS", created_at=recent),
                make_suite(None, coderabbit=coderabbit, created_at=recent),
            ]
        )
    ]

    script.main()

    assert github.added == label


def test_force_push_to_a_checked_commit_waits_for_coderabbit(
    script: ModuleType, github: FakeGitHub
):
    event = {"__typename": "HeadRefForcePushedEvent", "createdAt": ago(hours=1)}
    github.prs = [make_pr(events=[event])]

    script.main()

    assert github.added == set()


def test_check_that_ran_again_does_not_restart_the_wait_for_coderabbit(
    script: ModuleType, github: FakeGitHub
):
    rerun = make_suite(None, created_at=ago(hours=1))
    github.prs = [make_pr(suites=[GREEN, rerun])]

    script.main()

    assert github.added == {"ready-for-review"}


@pytest.mark.parametrize(
    ("body", "missing"),
    [
        pytest.param(
            BODY.replace("In my project", "<!-- hint -->"),
            '"How did you run into this?"',
            id="only-a-comment",
        ),
        pytest.param(BODY.replace("[x]", "[ ]"), '"Before you submit"', id="unticked"),
        pytest.param(
            BODY.replace("[x]", "[ ]").replace(
                "## Summary", "- [x] Docs updated\n\n## Summary"
            ),
            '"Before you submit"',
            id="other-checkbox-ticked",
        ),
        pytest.param(
            BODY.replace("- [x]", "- [x]\n- [ ]"),
            '"Before you submit"',
            id="empty-checkbox-ticked-above",
        ),
        pytest.param(
            BODY.replace("- [x]", "- [x] 👍\n- [ ]"),
            '"Before you submit"',
            id="emoji-checkbox-ticked-above",
        ),
        pytest.param(
            BODY.replace("## What happens before and after?\n", ""),
            '"What happens before and after?"',
            id="heading-removed",
        ),
        pytest.param("", '"Which issue does this close?"', id="empty"),
    ],
)
def test_incomplete_template_needs_author(
    script: ModuleType, github: FakeGitHub, body: str, missing: str
):
    github.prs = [make_pr(body=body)]

    script.main()

    assert github.added == {"needs-author"}
    assert missing in github.bodies[0]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(BODY.replace("\n", "\r\n"), id="windows-line-endings"),
        pytest.param(BODY.replace("[x]", "[X]"), id="capital-x"),
        pytest.param(BODY.replace("- [x]", "* [x]"), id="other-bullet"),
        pytest.param(BODY.replace("and will", "and\n  will"), id="wrapped-line"),
        pytest.param(
            BODY.replace("`AGENTS.md`", "AGENTS.md").replace("comment.", "comment"),
            id="other-punctuation",
        ),
        pytest.param(BODY.replace("Yes", "👍"), id="emoji-answer"),
    ],
)
def test_template_written_differently_is_complete(
    script: ModuleType, github: FakeGitHub, body: str
):
    github.prs = [make_pr(body=body)]

    script.main()

    assert github.added == {"ready-for-review"}


def test_template_changed_after_opening_is_not_required(
    script: ModuleType, github: FakeGitHub
):
    github.template_dates = [ago(days=5), ago(days=60)]
    github.prs = [make_pr(body="")]

    script.main()

    assert github.added == {"ready-for-review"}


@pytest.mark.parametrize(
    ("thread", "label"),
    [
        pytest.param(make_thread(CODERABBIT), "needs-author", id="unanswered"),
        pytest.param(
            make_thread(CODERABBIT, STRANGER), "needs-author", id="answered-by-stranger"
        ),
        pytest.param(
            make_thread(CODERABBIT, AUTHOR, CODERABBIT),
            "ready-for-review",
            id="answered-by-author",
        ),
        pytest.param(
            make_thread(CODERABBIT, *[STRANGER] * 150, AUTHOR),
            "ready-for-review",
            id="answered-late-in-a-long-thread",
        ),
        pytest.param(
            make_thread(CODERABBIT, MAINTAINER),
            "ready-for-review",
            id="answered-by-maintainer",
        ),
        pytest.param(
            make_thread(CODERABBIT, isResolved=True), "ready-for-review", id="resolved"
        ),
        pytest.param(
            make_thread(CODERABBIT, isOutdated=True), "ready-for-review", id="outdated"
        ),
        pytest.param(make_thread(STRANGER), "ready-for-review", id="not-a-bot"),
    ],
)
def test_bot_review_thread_needs_an_answer(
    script: ModuleType, github: FakeGitHub, thread: dict[str, Any], label: str
):
    github.prs = [make_pr(threads=[thread])]

    script.main()

    assert github.added == {label}


@pytest.mark.parametrize(
    ("review", "label"),
    [
        pytest.param({}, "needs-author", id="no-push-since"),
        pytest.param(
            {"commit": {"oid": "older"}}, "ready-for-review", id="pushed-since"
        ),
        pytest.param({"state": "APPROVED"}, "ready-for-review", id="approved"),
        pytest.param({"author": CODERABBIT}, "ready-for-review", id="by-a-bot"),
    ],
)
def test_requested_changes_need_a_push(
    script: ModuleType, github: FakeGitHub, review: dict[str, Any], label: str
):
    requested = {
        "state": "CHANGES_REQUESTED",
        "commit": {"oid": "head"},
        "author": MAINTAINER,
    }
    github.prs = [make_pr(reviews=[{**requested, **review}])]

    script.main()

    assert github.added == {label}


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"author": MAINTAINER}, id="maintainer"),
        pytest.param({"author": ADMIN}, id="admin"),
        pytest.param({"author": CODERABBIT}, id="bot"),
        pytest.param({"baseRefName": "feature"}, id="other-base"),
        pytest.param({"createdAt": ago(days=90)}, id="before-the-template"),
        pytest.param({"isDraft": True}, id="draft"),
    ],
)
def test_out_of_scope_pull_request_is_left_alone(
    script: ModuleType, github: FakeGitHub, fields: dict[str, Any]
):
    github.prs = [make_pr(suites=[RED], **fields)]

    script.main()

    assert github.writes == []


@pytest.mark.parametrize("template_dates", [[], [ago(days=60)]])
def test_since_variable_brings_in_older_pull_requests_without_the_template(
    script: ModuleType,
    github: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
    template_dates: list[str],
):
    monkeypatch.setenv("PR_TRIAGE_SINCE", ago(days=100)[:10])
    github.template_dates = template_dates
    github.prs = [make_pr(createdAt=ago(days=90), body="", author=None)]

    script.main()

    assert github.added == {"ready-for-review"}


@pytest.mark.parametrize("change", [{"isDraft": True}, {"state": "MERGED"}])
def test_pull_request_that_changes_during_the_run_is_left_alone(
    script: ModuleType, github: FakeGitHub, change: dict[str, Any]
):
    github.prs = [make_pr(suites=[RED])]
    github.on_read = lambda pr: {**pr, **change}

    script.main()

    assert github.writes == []


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"author": MAINTAINER}, id="maintainer"),
        pytest.param({"baseRefName": "feature"}, id="other-base"),
        pytest.param({"createdAt": ago(days=90)}, id="before-the-template"),
    ],
)
def test_out_of_scope_draft_keeps_its_labels(
    script: ModuleType, github: FakeGitHub, fields: dict[str, Any]
):
    github.prs = [make_pr(isDraft=True, labels=["ready-for-review"], **fields)]

    script.main()

    assert github.writes == []


def test_draft_loses_its_state_label_and_closing_warning(
    script: ModuleType, github: FakeGitHub
):
    comment = {
        "databaseId": 5,
        "body": "<!-- pr-triage -->\n\nIt will be closed",
        "createdAt": ago(days=1),
        "author": ACTIONS,
    }
    github.prs = [
        make_pr(
            isDraft=True,
            labels=["needs-author", "competing-pr", "bug"],
            comments=[comment],
        )
    ]

    script.main()

    assert github.removed == {"needs-author"}
    assert github.added == set()
    assert github.bodies == ["<!-- pr-triage -->\n\nDrafts are not checked."]


@pytest.mark.parametrize(
    ("since", "is_checked"),
    [
        ("2026-06-01", True),
        ("2026-06-02", False),
        ("2026-06-01T12:00:00", False),
        ("2026-06-01T12:00:00+02:00", True),
        ("2026-06-01T12:00:00+00:00", False),
    ],
)
def test_since_variable_respects_its_time_zone(
    script: ModuleType,
    github: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
    since: str,
    is_checked: bool,
):
    monkeypatch.setenv("PR_TRIAGE_SINCE", since)
    github.prs = [make_pr(createdAt="2026-06-01T11:00:00Z")]

    script.main()

    assert bool(github.added) == is_checked


def test_unknown_conflicts_are_read_again_and_then_left_alone(
    script: ModuleType, github: FakeGitHub
):
    github.prs = [make_pr(mergeable="UNKNOWN", labels=["needs-author"])]

    script.main()

    assert github.reads == [1, 1]
    assert github.writes == []


def test_competing_pull_requests_are_held_back_and_linked(
    script: ModuleType, github: FakeGitHub
):
    github.prs = [make_pr(1, issues=[7]), make_pr(2, issues=[7, 8]), make_pr(3)]

    script.main()

    assert [args[0] for args in github.writes if "labels[]=competing-pr" in args] == [
        f"repos/{REPO}/issues/1/labels",
        f"repos/{REPO}/issues/2/labels",
    ]
    assert "#2" in github.bodies[0]
    assert [
        args[0] for args in github.writes if "labels[]=ready-for-review" in args
    ] == [f"repos/{REPO}/issues/3/labels"]


def test_competing_label_removed_by_a_maintainer_is_not_added_again(
    script: ModuleType, github: FakeGitHub
):
    event = make_label_event("competing-pr", actor=MAINTAINER, added=False)
    github.prs = [
        make_pr(1, issues=[7], events=[event]),
        make_pr(2, isDraft=True, issues=[7]),
    ]

    script.main()

    assert github.added == {"ready-for-review"}


def test_competing_label_added_by_a_maintainer_stays(
    script: ModuleType, github: FakeGitHub
):
    events = [
        make_label_event("competing-pr", actor=MAINTAINER, added=False, days=3),
        make_label_event("competing-pr", actor=MAINTAINER, days=2),
    ]
    github.prs = [make_pr(labels=["competing-pr"], events=events)]

    script.main()

    assert github.writes == []


def test_competing_label_goes_away_with_the_other_pull_request(
    script: ModuleType, github: FakeGitHub
):
    event = make_label_event("competing-pr")
    github.prs = [make_pr(issues=[7], labels=["competing-pr"], events=[event])]

    script.main()

    assert github.removed == {"competing-pr"}
    assert github.added == {"ready-for-review"}


@pytest.mark.parametrize(
    ("events", "label"),
    [
        pytest.param([], set(), id="held"),
        pytest.param(
            [
                make_label_event("low-quality", actor=MAINTAINER, added=False, days=2),
                make_label_event("low-quality", actor=CODERABBIT, days=1),
            ],
            {"ready-for-review"},
            id="cleared-by-a-maintainer",
        ),
    ],
)
def test_low_quality_holds_a_pull_request_back(
    script: ModuleType,
    github: FakeGitHub,
    events: list[dict[str, Any]],
    label: set[str],
):
    github.prs = [make_pr(labels=["low-quality"], events=events)]

    script.main()

    assert github.added == label


def test_second_run_changes_nothing(script: ModuleType, github: FakeGitHub):
    github.prs = [make_pr(suites=[RED])]
    script.main()
    comment = {
        "databaseId": 5,
        "body": github.bodies[0],
        "createdAt": ago(hours=1),
        "author": ACTIONS,
    }
    github.writes.clear()
    github.prs = [
        make_pr(
            suites=[RED],
            labels=["needs-author"],
            comments=[comment],
            events=[make_label_event("needs-author", hours=1)],
        )
    ]

    script.main()

    assert github.writes == []


def test_fixed_pull_request_changes_label_and_comment(
    script: ModuleType, github: FakeGitHub
):
    comment = {
        "databaseId": 5,
        "body": "<!-- pr-triage -->\n\nold",
        "createdAt": ago(days=1),
        "author": ACTIONS,
    }
    forged = {**comment, "databaseId": 6, "author": STRANGER}
    github.prs = [make_pr(labels=["needs-author", "bug"], comments=[comment, forged])]

    script.main()

    assert github.removed == {"needs-author"}
    assert github.added == {"ready-for-review"}
    assert "Nothing is missing" in github.bodies[0]
    assert any(f"repos/{REPO}/issues/comments/5" in args for args in github.writes)


def test_dry_run_writes_nothing(
    script: ModuleType,
    github: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setenv("PR_TRIAGE_DRY_RUN", "true")
    github.prs = [
        make_pr(1, suites=[RED]),
        make_pr(2, isDraft=True, labels=["needs-author"]),
    ]

    script.main()

    assert github.writes == []
    assert "add needs-author" in capsys.readouterr().out


def make_waiting_pr(
    *,
    days: float = 20,
    reminded_days_ago: float | None = 5,
    comments: list[dict[str, Any]] | None = None,
    events: list[dict[str, Any]] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    reminder = {
        "databaseId": 6,
        "body": "<!-- pr-triage-reminder -->\n\nreminder",
        "createdAt": ago(days=reminded_days_ago or 0),
        "author": ACTIONS,
    }
    comment = {
        "databaseId": 5,
        "body": f"<!-- pr-triage -->\n\n<!-- head head since {ago(days=days)} -->",
        "createdAt": ago(days=days),
        "author": ACTIONS,
    }

    return make_pr(
        **{
            "suites": [RED],
            "labels": ["needs-author"],
            "comments": [
                comment,
                *([reminder] if reminded_days_ago is not None else []),
                *(comments or []),
            ],
            "events": [make_label_event("needs-author", days=days), *(events or [])],
            **fields,
        }
    )


@pytest.fixture
def closing(script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PR_TRIAGE_CLOSE", "true")


@pytest.mark.usefixtures("closing")
def test_abandoned_pull_request_is_closed(script: ModuleType, github: FakeGitHub):
    github.prs = [make_waiting_pr()]

    script.main()

    assert github.bodies[-1].startswith("<!-- pr-triage-closing -->")
    assert "ask for a reopen" in github.bodies[-1]
    assert "state=closed" in github.writes[-1]


@pytest.mark.usefixtures("closing")
@pytest.mark.parametrize(
    ("explained_days_ago", "is_explained"),
    [
        pytest.param(0, False, id="close-failed-last-time"),
        pytest.param(18, True, id="reopened-since"),
    ],
)
def test_closing_is_explained_once_per_wait(
    script: ModuleType,
    github: FakeGitHub,
    explained_days_ago: int,
    is_explained: bool,
):
    explanation = {
        "databaseId": 8,
        "body": "<!-- pr-triage-closing -->\n\nexplanation",
        "createdAt": ago(days=explained_days_ago),
        "author": ACTIONS,
    }
    reopened = {"__typename": "ReopenedEvent", "createdAt": ago(days=16)}
    github.prs = [
        make_waiting_pr(
            days=30, reminded_days_ago=4, comments=[explanation], events=[reopened]
        )
    ]

    script.main()

    assert github.is_closed
    assert any("ask for a reopen" in b for b in github.bodies) == is_explained


@pytest.mark.usefixtures("closing")
@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"days": 13}, id="too-early"),
        pytest.param({"reminded_days_ago": 2}, id="reminded-too-recently"),
        pytest.param(
            {
                "days": 30,
                "reminded_days_ago": 20,
                "comments": [
                    {
                        "databaseId": 7,
                        "body": "on it",
                        "createdAt": ago(days=15),
                        "author": AUTHOR,
                    }
                ],
            },
            id="reminded-before-the-last-answer",
        ),
        pytest.param(
            {
                "comments": [
                    {
                        "databaseId": 7,
                        "body": "on it",
                        "createdAt": ago(days=4),
                        "author": AUTHOR,
                    }
                ]
            },
            id="author-commented",
        ),
        pytest.param(
            {"threads": [make_thread(CODERABBIT, AUTHOR, days=4)]},
            id="author-answered-a-review-comment",
        ),
        pytest.param(
            {"answers": [{"createdAt": ago(days=4), "author": AUTHOR}]},
            id="author-answered-with-a-review",
        ),
        pytest.param(
            {"events": [make_label_event("needs-author", days=4)]}, id="labeled-again"
        ),
        pytest.param(
            {"events": [{"__typename": "ReopenedEvent", "createdAt": ago(days=4)}]},
            id="reopened",
        ),
        pytest.param(
            {"suites": [GREEN], "labels": ["needs-author", "low-quality"]},
            id="only-flagged",
        ),
    ],
)
def test_pull_request_is_not_closed(
    script: ModuleType, github: FakeGitHub, fields: dict[str, Any]
):
    github.prs = [make_waiting_pr(**fields)]

    script.main()

    assert not github.is_closed


@pytest.mark.usefixtures("closing")
def test_push_restarts_the_wait_and_is_recorded(script: ModuleType, github: FakeGitHub):
    github.prs = [make_waiting_pr(headRefOid="new")]
    started_at = ago()

    script.main()

    (body,) = github.bodies
    recorded = re.search(r"<!-- head new since (\S+) -->", body)
    assert recorded
    assert recorded[1] >= started_at


def test_run_needs_a_start_date(script: ModuleType, github: FakeGitHub):
    github.template_dates = []

    with pytest.raises(SystemExit, match="PR_TRIAGE_SINCE"):
        script.main()


@pytest.mark.usefixtures("closing")
@pytest.mark.parametrize(
    "change",
    [
        {"suites": [GREEN]},
        {"state": "MERGED"},
        {"isDraft": True},
        {"headRefOid": "new"},
    ],
)
def test_pull_request_that_changes_right_before_closing_is_not_closed(
    script: ModuleType, github: FakeGitHub, change: dict[str, Any]
):
    github.prs = [make_waiting_pr()]
    github.on_read = lambda pr: (
        pr if len(github.reads) == 1 else make_waiting_pr(**change)
    )

    script.main()

    assert github.reads == [1, 1]
    assert not github.is_closed


@pytest.mark.usefixtures("closing")
@pytest.mark.parametrize(
    ("days", "reminded_days_ago", "is_reminded"),
    [(10, None, False), (12, None, True), (40, None, True), (13, 1, False)],
)
def test_reminder_comes_before_closing(
    script: ModuleType,
    github: FakeGitHub,
    days: int,
    reminded_days_ago: int | None,
    is_reminded: bool,
):
    github.prs = [make_waiting_pr(days=days, reminded_days_ago=reminded_days_ago)]

    script.main()

    reminders = [
        b for b in github.bodies if b.startswith("<!-- pr-triage-reminder -->")
    ]
    assert len(reminders) == is_reminded
    assert not github.is_closed


def test_closing_is_off_by_default(
    script: ModuleType, github: FakeGitHub, capsys: pytest.CaptureFixture[str]
):
    github.prs = [
        make_waiting_pr(number=1, days=20, reminded_days_ago=None),
        make_waiting_pr(number=2, days=12, reminded_days_ago=None),
    ]

    script.main()

    out = capsys.readouterr().out
    assert "would close" in out
    assert "would remind" in out
    assert not github.is_closed
    assert not any("closed" in body for body in github.bodies)


@pytest.mark.usefixtures("closing")
@pytest.mark.parametrize("failing_read", [1, 2], ids=["first-read", "before-closing"])
def test_api_failure_skips_only_that_pull_request(
    script: ModuleType,
    github: FakeGitHub,
    capsys: pytest.CaptureFixture[str],
    failing_read: int,
):
    def fail(pr: dict[str, Any]) -> dict[str, Any]:
        if github.reads == [1] * failing_read:
            raise subprocess.CalledProcessError(1, "gh")
        return pr

    github.prs = [make_waiting_pr(number=1), make_pr(2)]
    github.on_read = fail

    with pytest.raises(SystemExit, match="#1"):
        script.main()

    assert not github.is_closed
    assert github.added == {"ready-for-review"}
    assert "| #2 | ready-for-review |" in capsys.readouterr().out


def test_response_recorded_from_github(script: ModuleType, github: FakeGitHub):
    recorded = json.loads(RECORDED_PR.read_text(encoding="utf-8"))
    github.template_dates = ["2026-01-01T00:00:00Z"]
    github.prs = [recorded]

    script.main()

    assert github.added == {"needs-author"}
    assert "#discussion_r5011994031, " in github.bodies[0]
    assert "#discussion_r5122047203" in github.bodies[0]
    assert "Fix the failing checks" not in github.bodies[0]
