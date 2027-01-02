"""Label outside pull requests by what they wait for, and close abandoned ones.

Every run works out the labels from the current state on GitHub and applies the
difference, so a failed or repeated run needs no cleanup. CONTRIBUTING.md explains
the rules to contributors.
"""

import functools
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

TEMPLATE = Path(__file__).parents[1] / "pull_request_template.md"

NEEDS_AUTHOR = "needs-author"
APPROVE_CI = "approve-ci"
READY = "ready-for-review"
STATES = {NEEDS_AUTHOR, APPROVE_CI, READY}
COMPETING = "competing-pr"
LOW_QUALITY = "low-quality"

CLOSE_AFTER = timedelta(days=14)
REMIND_AFTER = timedelta(days=11)
CODERABBIT_TIMEOUT = timedelta(hours=24)

COMMENT_MARKER = "<!-- pr-triage -->"
REMINDER_MARKER = "<!-- pr-triage-reminder -->"
CLOSING_MARKER = "<!-- pr-triage-closing -->"

LIST_QUERY = """
query($owner: String!, $name: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef {
      target {
        ... on Commit {
          history(first: 100, path: ".github/pull_request_template.md") {
            nodes { committedDate }
          }
        }
      }
    }
    pullRequests(states: OPEN, first: 100, after: $endCursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        createdAt
        isDraft
        baseRefName
        author { __typename login }
        labels(first: 50) { nodes { name } }
        closingIssuesReferences(first: 10) { nodes { url } }
      }
    }
  }
}
"""

# One pull request at a time, because GitHub's resource limits reject this query for
# pages of 25
DETAIL_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      state
      body
      createdAt
      isDraft
      baseRefName
      headRefOid
      mergeable
      author { __typename login }
      labels(first: 50) { nodes { name } }
      latestOpinionatedReviews(first: 20, writersOnly: true) {
        nodes { state commit { oid } author { __typename login } }
      }
      reviews(last: 100) { nodes { createdAt author { __typename login } } }
      reviewThreads(last: 100) {
        nodes {
          isResolved
          isOutdated
          first: comments(first: 1) { nodes { url author { __typename login } } }
          comments(last: 100) { nodes { createdAt author { __typename login } } }
        }
      }
      comments(last: 100) {
        nodes { databaseId body createdAt author { __typename login } }
      }
      timelineItems(
        last: 100
        itemTypes: [
          LABELED_EVENT, UNLABELED_EVENT, REOPENED_EVENT, HEAD_REF_FORCE_PUSHED_EVENT
        ]
      ) {
        nodes {
          __typename
          ... on LabeledEvent { createdAt label { name } actor { __typename } }
          ... on UnlabeledEvent { createdAt label { name } actor { __typename } }
          ... on ReopenedEvent { createdAt }
          ... on HeadRefForcePushedEvent { createdAt }
        }
      }
      commits(last: 1) {
        nodes {
          commit {
            status { context(name: "pre-commit.ci - pr") { state } }
            checkSuites(first: 50) {
              nodes {
                createdAt
                status
                conclusion
                workflowRun { workflow { name } }
                required: checkRuns(
                  first: 5, filterBy: { checkName: "Required CI" }
                ) { nodes { conclusion } }
                coderabbit: checkRuns(
                  first: 5, filterBy: { checkName: "CodeRabbit" }
                ) { nodes { conclusion } }
              }
            }
          }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True, kw_only=True)
class Config:
    repo: str
    since: datetime
    template_since: datetime | None
    can_close: bool
    now: datetime


@dataclass(frozen=True, kw_only=True)
class Verdict:
    state: str | None
    problems: list[str]
    held_by: list[str]
    ci: str
    head: str
    head_since: datetime
    waiting_since: datetime


def gh(*args: str) -> Any:
    result = subprocess.run(  # noqa: S603
        ["gh", "api", *args],  # noqa: S607
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )

    return json.loads(result.stdout) if result.stdout.strip() else None


def query(repo: str, text: str, *args: str) -> Any:
    owner, name = repo.split("/")

    return gh(
        "graphql",
        "-f",
        f"query={text}",
        "-f",
        f"owner={owner}",
        "-f",
        f"name={name}",
        *args,
    )


def fetch(repo: str, number: int) -> dict[str, Any]:
    response = query(repo, DETAIL_QUERY, "-F", f"number={number}")

    return response["data"]["repository"]["pullRequest"]


@functools.cache
def is_maintainer(repo: str, login: str) -> bool:
    response = gh(f"repos/{repo}/collaborators/{login}/permission")

    return response["permission"] in {"admin", "write"}


def is_bot(actor: dict[str, Any] | None) -> bool:
    return actor is not None and actor["__typename"] == "Bot"


def get_login(actor: dict[str, Any] | None) -> str:
    # GitHub returns no author when the account was deleted
    return actor["login"] if actor else "ghost"


def get_labels(pr: dict[str, Any]) -> set[str]:
    return {label["name"] for label in pr["labels"]["nodes"]}


def is_in_scope(pr: dict[str, Any], config: Config) -> bool:
    return (
        pr["baseRefName"] == "main"
        and datetime.fromisoformat(pr["createdAt"]) >= config.since
        and not is_bot(pr["author"])
        and not is_maintainer(config.repo, get_login(pr["author"]))
    )


def find_unanswered_sections(body: str) -> list[str]:
    def parse(text: str) -> dict[str, str]:
        text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
        parts = re.split(r"^## +(.+?)\s*$", text, flags=re.MULTILINE)

        return dict(zip(parts[1::2], parts[2::2], strict=True))

    def get_words(text: str) -> str:
        return " ".join(re.findall(r"\[[x ]?\]|\w+", text.lower()))

    answers = parse(body)
    sections = []

    for heading, content in parse(TEMPLATE.read_text(encoding="utf-8")).items():
        answer = answers.get(heading, "")
        checkbox = content.replace("[ ]", "[x]")
        if not answer.strip() or get_words(checkbox) not in get_words(answer):
            sections.append(heading)

    return sections


def get_ci(commit: dict[str, Any]) -> str:
    """Return `passed`, `failed`, `running` or `stopped`.

    `stopped` means that only a maintainer can get it going again.
    """
    pre_commit = ((commit["status"] or {}).get("context") or {}).get("state")
    if pre_commit == "FAILURE":
        return "failed"

    suites = [
        suite
        for suite in commit["checkSuites"]["nodes"]
        if suite["workflowRun"]
        and suite["workflowRun"]["workflow"]["name"].endswith("Unit tests")
    ]
    if not suites:
        return "stopped"

    suite = max(suites, key=lambda suite: suite["createdAt"])
    if suite["status"] != "COMPLETED":
        return "running"

    # A run that waits for approval, or waited for too long, has no Required CI. In a
    # cancelled run it failed, but not because of the author.
    required = suite["required"]["nodes"]
    if not required or suite["conclusion"] == "CANCELLED":
        return "stopped"
    if required[0]["conclusion"] != "SUCCESS":
        return "failed"
    if pre_commit == "PENDING":
        return "running"

    return "passed" if pre_commit == "SUCCESS" else "stopped"


def find_unanswered_threads(pr: dict[str, Any], config: Config) -> list[str]:
    author = get_login(pr["author"])
    urls = []

    for thread in pr["reviewThreads"]["nodes"]:
        first = thread["first"]["nodes"][0]
        if thread["isResolved"] or thread["isOutdated"] or not is_bot(first["author"]):
            continue

        people = {
            get_login(comment["author"])
            for comment in thread["comments"]["nodes"]
            if not is_bot(comment["author"])
        }
        if author not in people and not any(
            is_maintainer(config.repo, login) for login in people
        ):
            urls.append(first["url"])

    return urls


def get_human_choice(pr: dict[str, Any], label: str) -> bool | None:
    """Return whether a person last added or removed the label, or None for nobody."""
    choices = [
        event["__typename"] == "LabeledEvent"
        for event in pr["timelineItems"]["nodes"]
        if "label" in event
        and event["label"]["name"] == label
        and not is_bot(event["actor"])
    ]

    return choices[-1] if choices else None


def evaluate(pr: dict[str, Any], config: Config, *, has_competition: bool) -> Verdict:
    commit = pr["commits"]["nodes"][0]["commit"]
    events = pr["timelineItems"]["nodes"]
    author = get_login(pr["author"])
    labels = get_labels(pr)

    problems = []
    if (
        config.template_since
        and datetime.fromisoformat(pr["createdAt"]) >= config.template_since
        and (sections := find_unanswered_sections(pr["body"]))
    ):
        problems.append(
            "Fill in these sections of the pull request template: "
            + ", ".join(f'"{section}"' for section in sections)
        )
    if urls := find_unanswered_threads(pr, config):
        problems.append(
            "Fix, answer or resolve these review comments: " + ", ".join(urls)
        )
    ci = get_ci(commit)
    if ci == "failed":
        problems.append("Fix the failing checks (`Required CI` or `pre-commit.ci`)")
    if pr["mergeable"] == "CONFLICTING":
        problems.append("Solve the conflicts with `main`")
    if any(
        review["state"] == "CHANGES_REQUESTED"
        and not is_bot(review["author"])
        and review["commit"]
        and review["commit"]["oid"] == pr["headRefOid"]
        for review in pr["latestOpinionatedReviews"]["nodes"]
    ):
        problems.append("Push the changes that a maintainer asked for")

    choice = get_human_choice(pr, COMPETING)
    held_by = [COMPETING] if (has_competition if choice is None else choice) else []
    if LOW_QUALITY in labels and get_human_choice(pr, LOW_QUALITY) is not False:
        held_by.append(LOW_QUALITY)

    state = None
    if problems:
        state = NEEDS_AUTHOR
    elif not held_by:
        if ci == "stopped":
            state = APPROVE_CI
        elif ci == "passed":
            suites = commit["checkSuites"]["nodes"]
            # GitHub no longer says when a commit was pushed. Its first check is closest,
            # except after a force push to a commit that was checked before
            pushed_at = max(
                [
                    min(suite["createdAt"] for suite in suites),
                    *(
                        event["createdAt"]
                        for event in events
                        if event["__typename"] == "HeadRefForcePushedEvent"
                    ),
                ]
            )
            if config.now - datetime.fromisoformat(
                pushed_at
            ) >= CODERABBIT_TIMEOUT or any(
                run["conclusion"] == "SUCCESS"
                for suite in suites
                for run in suite["coderabbit"]["nodes"]
            ):
                state = READY

    # Commit and check dates can be older than the push, so the comment records when
    # this script first saw the commit
    comment = find_comment(pr, COMMENT_MARKER)
    seen = comment and re.search(
        rf"<!-- head {pr['headRefOid']} since (\S+) -->", comment["body"]
    )
    head_since = datetime.fromisoformat(seen[1]) if seen else config.now

    labeled_at = [
        event["createdAt"]
        for event in events
        if event["__typename"] == "LabeledEvent"
        and event["label"]["name"] == NEEDS_AUTHOR
    ]
    waiting_since = config.now
    if NEEDS_AUTHOR in labels and labeled_at:
        answered_at = datetime.fromisoformat(
            max(
                [
                    labeled_at[-1],
                    *(
                        comment["createdAt"]
                        for comments in (
                            pr["comments"],
                            pr["reviews"],
                            *(
                                thread["comments"]
                                for thread in pr["reviewThreads"]["nodes"]
                            ),
                        )
                        for comment in comments["nodes"]
                        if get_login(comment["author"]) == author
                    ),
                    *(
                        event["createdAt"]
                        for event in events
                        if event["__typename"] == "ReopenedEvent"
                    ),
                ]
            )
        )
        waiting_since = max(head_since, answered_at)

    return Verdict(
        state=state,
        problems=problems,
        held_by=held_by,
        ci=ci,
        head=pr["headRefOid"],
        head_since=head_since,
        waiting_since=waiting_since,
    )


def write_comment(verdict: Verdict, rivals: list[int], config: Config) -> str | None:
    paragraphs = []
    if verdict.problems:
        paragraphs.append(
            "Thanks for the pull request! It needs this from you before a maintainer "
            "looks at it:"
        )
        paragraphs.append("\n".join(f"- {problem}" for problem in verdict.problems))
        paragraphs.append(
            f"<!-- head {verdict.head} since {verdict.head_since:%Y-%m-%dT%H:%M:%SZ} -->"
        )
    if COMPETING in verdict.held_by and rivals:
        paragraphs.append(
            "Another open pull request closes the same issue: "
            + ", ".join(f"#{number}" for number in rivals)
            + ". A maintainer will decide which one to continue with."
        )
    if verdict.state == NEEDS_AUTHOR and config.can_close:
        paragraphs.append(
            f"It will be closed after {CLOSE_AFTER.days} days without a push or a "
            "comment from you."
        )
    if not paragraphs:
        return None

    paragraphs.append(
        f"<sub>Updated every hour. [How this works](https://github.com/{config.repo}"
        "/blob/main/CONTRIBUTING.md#what-happens-after-you-open-it)</sub>"
    )

    return "\n\n".join([COMMENT_MARKER, *paragraphs])


def find_comment(pr: dict[str, Any], marker: str) -> dict[str, Any] | None:
    comments = [
        comment
        for comment in pr["comments"]["nodes"]
        if get_login(comment["author"]) == "github-actions"
        and comment["body"].startswith(marker)
    ]

    return comments[-1] if comments else None


def get_posted_at(pr: dict[str, Any], verdict: Verdict, marker: str) -> datetime | None:
    """Return when the comment was posted, if that was during the current wait."""
    comment = find_comment(pr, marker)
    if comment is None:
        return None
    posted_at = datetime.fromisoformat(comment["createdAt"])

    return posted_at if posted_at > verdict.waiting_since else None


def get_close_date(pr: dict[str, Any], verdict: Verdict, config: Config) -> datetime:
    # No reminders are posted while closing is off
    if not config.can_close:
        return verdict.waiting_since + CLOSE_AFTER

    reminded_at = get_posted_at(pr, verdict, REMINDER_MARKER) or max(
        config.now, verdict.waiting_since + REMIND_AFTER
    )

    return max(
        verdict.waiting_since + CLOSE_AFTER, reminded_at + CLOSE_AFTER - REMIND_AFTER
    )


def triage(
    number: int, rivals: list[int], config: Config, *, is_dry_run: bool
) -> list[str]:
    """Bring one pull request up to date, and return its row of the summary."""
    pr = fetch(config.repo, number)
    if pr["mergeable"] == "UNKNOWN":
        # GitHub works it out in the background after the first request
        time.sleep(5)
        pr = fetch(config.repo, number)
    if pr["state"] != "OPEN" or not is_in_scope(pr, config):
        return [f"#{number}", "", "", "", "changed during the run, skipped"]

    labels = get_labels(pr)
    comment = find_comment(pr, COMMENT_MARKER)
    actions = []
    api = f"repos/{config.repo}/issues"

    def write(description: str, *args: str) -> None:
        actions.append(description)
        if not is_dry_run:
            gh(*args)

    def update(wanted: set[str], body: str | None, idle_text: str) -> None:
        if comment and body is None:
            body = f"{COMMENT_MARKER}\n\n{idle_text}"
        if body and comment is None:
            write("comment", f"{api}/{number}/comments", "-f", f"body={body}")
        elif body and comment and comment["body"] != body:
            write(
                "update comment",
                "-X",
                "PATCH",
                f"{api}/comments/{comment['databaseId']}",
                "-f",
                f"body={body}",
            )

        for label in sorted(((STATES | {COMPETING}) & labels) - wanted):
            write(f"remove {label}", "-X", "DELETE", f"{api}/{number}/labels/{label}")
        for label in sorted(wanted - labels):
            write(f"add {label}", f"{api}/{number}/labels", "-f", f"labels[]={label}")

    if pr["isDraft"]:
        # The label goes last, because drafts without one are not read again
        update({COMPETING} & labels, None, "Drafts are not checked.")
        return [f"#{number}", "draft", "", "", "<br>".join(actions)]
    if pr["mergeable"] == "UNKNOWN":
        return [f"#{number}", "", "", "", "conflicts unknown, skipped"]

    verdict = evaluate(pr, config, has_competition=bool(rivals))
    update(
        {
            *([verdict.state] if verdict.state else []),
            *({COMPETING} & set(verdict.held_by)),
        },
        write_comment(verdict, rivals, config),
        "Nothing is missing from you right now.",
    )

    if verdict.state == NEEDS_AUTHOR:
        close_date = get_close_date(pr, verdict, config)

        if config.now >= close_date:
            if not config.can_close:
                actions.append("would close")
            else:
                # Read it again, because the author may have answered since
                latest = fetch(config.repo, number)
                if (
                    latest["state"] == "OPEN"
                    and not latest["isDraft"]
                    and is_in_scope(latest, config)
                ):
                    verdict = evaluate(latest, config, has_competition=bool(rivals))
                    if verdict.state == NEEDS_AUTHOR and config.now >= get_close_date(
                        latest, verdict, config
                    ):
                        if get_posted_at(latest, verdict, CLOSING_MARKER) is None:
                            write(
                                "say why",
                                f"{api}/{number}/comments",
                                "-f",
                                f"body={CLOSING_MARKER}\n\nClosing this because it "
                                f"waited {CLOSE_AFTER.days} days for an answer. To "
                                "continue, push your changes or answer what is listed "
                                "above, then ask for a reopen in a comment.",
                            )
                        write(
                            "close",
                            "-X",
                            "PATCH",
                            f"repos/{config.repo}/pulls/{number}",
                            "-f",
                            "state=closed",
                        )
        elif (
            config.now >= verdict.waiting_since + REMIND_AFTER
            and get_posted_at(pr, verdict, REMINDER_MARKER) is None
        ):
            if not config.can_close:
                actions.append("would remind")
            else:
                write(
                    "remind",
                    f"{api}/{number}/comments",
                    "-f",
                    f"body={REMINDER_MARKER}\n\nThis pull request still waits for "
                    f"you. It will be closed on {close_date:%d %B %Y} unless you push "
                    "or comment. The first comment by this bot lists what is missing.",
                )
        actions.append(f"closing date {close_date:%Y-%m-%d}")

    return [
        f"#{number}",
        ", ".join([verdict.state or "none", *verdict.held_by]),
        verdict.ci,
        "<br>".join(verdict.problems),
        "<br>".join(actions),
    ]


def main() -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    is_dry_run = os.environ.get("PR_TRIAGE_DRY_RUN") == "true"
    pages = query(repo, LIST_QUERY, "--paginate", "--slurp")

    # An edited template doesn't apply to pull requests that were opened before it
    template_dates = [
        datetime.fromisoformat(commit["committedDate"])
        for commit in pages[0]["data"]["repository"]["defaultBranchRef"]["target"][
            "history"
        ]["nodes"]
    ]
    if value := os.environ.get("PR_TRIAGE_SINCE"):
        since = datetime.fromisoformat(value)
        if since.tzinfo is None:
            since = since.replace(tzinfo=UTC)
    elif template_dates:
        since = min(template_dates)
    else:
        sys.exit("Set PR_TRIAGE_SINCE: the template isn't on the default branch yet")

    config = Config(
        repo=repo,
        since=since,
        template_since=max(template_dates, default=None),
        can_close=os.environ.get("PR_TRIAGE_CLOSE") == "true",
        now=datetime.now(UTC),
    )

    prs = [
        pr
        for page in pages
        for pr in page["data"]["repository"]["pullRequests"]["nodes"]
    ]
    rows = []
    failed = []

    for pr in prs:
        number = pr["number"]
        issues = {issue["url"] for issue in pr["closingIssuesReferences"]["nodes"]}
        rivals = sorted(
            other["number"]
            for other in prs
            if other["number"] != number
            and issues
            & {issue["url"] for issue in other["closingIssuesReferences"]["nodes"]}
        )

        try:
            if is_in_scope(pr, config) and (
                not pr["isDraft"] or STATES & get_labels(pr)
            ):
                rows.append(triage(number, rivals, config, is_dry_run=is_dry_run))
        except subprocess.CalledProcessError:
            failed.append(f"#{number}")
            rows.append([f"#{number}", "", "", "", "failed, see the log"])

    summary = "\n".join(
        [
            (
                f"{'Dry run' if is_dry_run else 'Triage'} of {len(rows)} pull requests, "
                f"closing is {'on' if config.can_close else 'off'}"
            ),
            "",
            "| PR | State | CI | Missing | Actions |",
            "| --- | --- | --- | --- | --- |",
            *(f"| {' | '.join(row)} |" for row in rows),
        ]
    )
    print(summary)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as file:
            file.write(summary + "\n")

    if failed:
        sys.exit(f"GitHub calls failed for {', '.join(failed)}")


if __name__ == "__main__":
    main()
