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

GITHUB = Path(__file__).parents[1]
TEMPLATE = GITHUB / "pull_request_template.md"
TRUSTED = GITHUB / "trusted-contributors.txt"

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
          comments(first: 20) {
            nodes { url createdAt author { __typename login } }
          }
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
            committedDate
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
    trusted: frozenset[str]
    can_close: bool
    now: datetime


@dataclass(frozen=True, kw_only=True)
class Verdict:
    state: str | None
    problems: list[str]
    held_by: list[str]
    ci: str
    waiting_since: datetime
    closable: bool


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
        and not pr["isDraft"]
        and not is_bot(pr["author"])
        and not is_maintainer(config.repo, get_login(pr["author"]))
    )


def find_unanswered_sections(body: str) -> list[str]:
    def parse(text: str) -> dict[str, str]:
        text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
        parts = re.split(r"^## +(.+?)\s*$", text, flags=re.MULTILINE)

        return dict(zip(parts[1::2], parts[2::2], strict=True))

    answers = parse(body)

    return [
        heading
        for heading, content in parse(TEMPLATE.read_text(encoding="utf-8")).items()
        if not (
            re.search(r"^\s*[-*] \[[xX]\]", answers.get(heading, ""), re.MULTILINE)
            if "- [ ]" in content
            else answers.get(heading, "").strip()
        )
    ]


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
        first, *replies = thread["comments"]["nodes"]
        if thread["isResolved"] or thread["isOutdated"] or not is_bot(first["author"]):
            continue

        people = {
            get_login(reply["author"])
            for reply in replies
            if not is_bot(reply["author"])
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
    is_trusted = author.lower() in config.trusted
    labels = get_labels(pr)

    # GitHub no longer says when a commit was pushed, but its checks start right then
    pushed_at = max(
        min(
            (suite["createdAt"] for suite in commit["checkSuites"]["nodes"]),
            default=commit["committedDate"],
        ),
        *(
            event["createdAt"]
            for event in events
            if event["__typename"] == "HeadRefForcePushedEvent"
        ),
        "",
    )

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
    if (
        LOW_QUALITY in labels
        and not is_trusted
        and get_human_choice(pr, LOW_QUALITY) is not False
    ):
        held_by.append(LOW_QUALITY)

    is_reviewed = config.now - datetime.fromisoformat(
        pushed_at
    ) >= CODERABBIT_TIMEOUT or any(
        run["conclusion"] == "SUCCESS"
        for suite in commit["checkSuites"]["nodes"]
        for run in suite["coderabbit"]["nodes"]
    )
    state = None
    if problems:
        state = NEEDS_AUTHOR
    elif not held_by:
        if ci == "stopped":
            state = APPROVE_CI
        elif ci == "passed" and is_reviewed:
            state = READY

    labeled_at = [
        event["createdAt"]
        for event in events
        if event["__typename"] == "LabeledEvent"
        and event["label"]["name"] == NEEDS_AUTHOR
    ]
    waiting_since = config.now
    if NEEDS_AUTHOR in labels and labeled_at:
        waiting_since = datetime.fromisoformat(
            max(
                labeled_at[-1],
                pushed_at,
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
            )
        )

    return Verdict(
        state=state,
        problems=problems,
        held_by=held_by,
        ci=ci,
        waiting_since=waiting_since,
        closable=state == NEEDS_AUTHOR and bool(config.trusted) and not is_trusted,
    )


def write_comment(verdict: Verdict, rivals: list[int], config: Config) -> str | None:
    paragraphs = []
    if verdict.problems:
        paragraphs.append(
            "Thanks for the pull request! It needs this from you before a maintainer "
            "looks at it:"
        )
        paragraphs.append("\n".join(f"- {problem}" for problem in verdict.problems))
    if COMPETING in verdict.held_by and rivals:
        paragraphs.append(
            "Another open pull request closes the same issue: "
            + ", ".join(f"#{number}" for number in rivals)
            + ". A maintainer will decide which one to continue with."
        )
    if verdict.closable and config.can_close:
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
    if pr["mergeable"] == "UNKNOWN":
        return [f"#{number}", "", "", "", "conflicts unknown, skipped"]

    verdict = evaluate(pr, config, has_competition=bool(rivals))
    actions = []
    api = f"repos/{config.repo}/issues"

    def write(description: str, *args: str) -> None:
        actions.append(description)
        if not is_dry_run:
            gh(*args)

    labels = get_labels(pr)
    wanted = {verdict.state} if verdict.state else set()
    if COMPETING in verdict.held_by:
        wanted.add(COMPETING)

    for label in sorted(((STATES | {COMPETING}) & labels) - wanted):
        write(f"remove {label}", "-X", "DELETE", f"{api}/{number}/labels/{label}")
    for label in sorted(wanted - labels):
        write(f"add {label}", f"{api}/{number}/labels", "-f", f"labels[]={label}")

    comment = find_comment(pr, COMMENT_MARKER)
    body = write_comment(verdict, rivals, config)
    if comment and body is None:
        body = f"{COMMENT_MARKER}\n\nNothing is missing from you right now."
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

    if verdict.closable:
        close_date = get_close_date(pr, verdict, config)

        if config.now >= close_date:
            if not config.can_close:
                actions.append("would close")
            else:
                # Read it again, because the author may have answered since
                latest = fetch(config.repo, number)
                if latest["state"] == "OPEN" and is_in_scope(latest, config):
                    verdict = evaluate(latest, config, has_competition=bool(rivals))
                    if verdict.closable and config.now >= get_close_date(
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
    since = os.environ.get("PR_TRIAGE_SINCE")
    if not since and not template_dates:
        sys.exit("Set PR_TRIAGE_SINCE: the template isn't on the default branch yet")

    config = Config(
        repo=repo,
        since=(
            datetime.fromisoformat(since).replace(tzinfo=UTC)
            if since
            else min(template_dates)
        ),
        template_since=max(template_dates, default=None),
        trusted=frozenset(
            line.strip().lower()
            for line in (
                TRUSTED.read_text(encoding="utf-8").splitlines()
                if TRUSTED.exists()
                else []
            )
            if line.strip() and not line.startswith("#")
        ),
        can_close=os.environ.get("PR_TRIAGE_CLOSE") == "true",
        now=datetime.now(UTC),
    )

    prs = [
        pr
        for page in pages
        for pr in page["data"]["repository"]["pullRequests"]["nodes"]
    ]
    rows = []

    try:
        for pr in prs:
            number = pr["number"]

            if pr["isDraft"]:
                for label in sorted(STATES & get_labels(pr)):
                    rows.append([f"#{number}", "draft", "", "", f"remove {label}"])
                    if not is_dry_run:
                        gh(
                            "-X",
                            "DELETE",
                            f"repos/{repo}/issues/{number}/labels/{label}",
                        )
            elif is_in_scope(pr, config):
                issues = {
                    issue["url"] for issue in pr["closingIssuesReferences"]["nodes"]
                }
                rivals = sorted(
                    other["number"]
                    for other in prs
                    if other["number"] != number
                    and issues
                    & {
                        issue["url"]
                        for issue in other["closingIssuesReferences"]["nodes"]
                    }
                )
                rows.append(triage(number, rivals, config, is_dry_run=is_dry_run))
    finally:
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


if __name__ == "__main__":
    main()
