from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
import json
from math import tau
from pathlib import Path
import re
import subprocess
from time import sleep


LOGIN = "Luis-Angel-G"
REPO_REF = "id visibility"
REPO_DETAILS = "id visibility owner { login __typename } primaryLanguage { name color }"
PAGE_SIZE = 100
CONTRIBUTIONS = (
    "commitContributionsByRepository",
    "issueContributionsByRepository",
    "pullRequestContributionsByRepository",
    "pullRequestReviewContributionsByRepository",
)


def github_query(query, variables):
    request = json.dumps({"query": query, "variables": variables})
    for attempt in range(3):
        try:
            response = subprocess.run(
                ["gh", "api", "graphql", "--input", "-"],
                input=request,
                text=True,
                capture_output=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired as error:
            if attempt == 2:
                raise RuntimeError("GitHub GraphQL did not respond within 30 seconds.") from error
        else:
            if response.returncode == 0:
                break
            retryable = re.search(r"\bHTTP (429|5\d\d)\b", response.stderr)
            if attempt == 2 or not retryable:
                # Report the status without printing a response that may contain account data.
                status = re.search(r"\bHTTP \d{3}\b", response.stderr)
                detail = f" ({status.group()})" if status else ""
                raise RuntimeError(f"GitHub GraphQL request failed{detail}.")
        sleep(2 ** attempt)
    data = json.loads(response.stdout)
    if data.get("errors") or not isinstance(data.get("data"), dict):
        raise RuntimeError("GitHub returned incomplete GraphQL data.")
    return data["data"]


def user_query(fields, variables="", **values):
    data = github_query(
        f"query($login: String!{variables}) {{ user(login: $login) {{ {fields} }} }}",
        {"login": LOGIN, **values},
    )
    if not data.get("user"):
        raise RuntimeError("GitHub returned no profile data.")
    return data["user"]


def pages(field, arguments, selection):
    cursor = None
    seen_cursors = set()
    while True:
        page = user_query(
            f"""{field}(first: {PAGE_SIZE}, after: $cursor {arguments}) {{
              nodes {{ {selection} }}
              pageInfo {{ hasNextPage endCursor }}
            }}""",
            ", $cursor: String",
            cursor=cursor,
        )[field]
        yield from (node for node in page["nodes"] if node is not None)
        page_info = page["pageInfo"]
        if not page_info["hasNextPage"]:
            return
        cursor = page_info["endCursor"]
        if not cursor or cursor in seen_cursors:
            raise RuntimeError(f"GitHub pagination stalled on {field}.")
        seen_cursors.add(cursor)


def history(start, end):
    # Split busy date ranges when GitHub caps repositories or days with commits.
    fields = " ".join(
        f"{field}(maxRepositories: {PAGE_SIZE}) {{ repository {{ {REPO_REF} }} "
        + (f"contributions(first: {PAGE_SIZE}) {{ nodes {{ commitCount }} pageInfo {{ hasNextPage }} }} "
           if field == "commitContributionsByRepository" else "")
        + "}"
        for field in CONTRIBUTIONS
    )
    collection = user_query(
        f"contributionsCollection(from: $start, to: $end) {{ {fields} }}",
        ", $start: DateTime!, $end: DateTime!",
        start=start.isoformat(),
        end=end.isoformat(),
    )["contributionsCollection"]
    commit_groups = collection["commitContributionsByRepository"]
    if any(len(group) >= PAGE_SIZE for group in collection.values()) or any(
        entry["contributions"]["pageInfo"]["hasNextPage"] for entry in commit_groups
    ):
        if end - start < timedelta(days=1):
            raise RuntimeError("GitHub's contribution limit was reached within one day.")
        midpoint = (start + (end - start) // 2).replace(hour=0, minute=0, second=0, microsecond=0)
        midpoint = max(midpoint, start + timedelta(days=1))
        yield from history(start, midpoint - timedelta(seconds=1))
        yield from history(midpoint, end)
        return
    for group in collection.values():
        for entry in group:
            days = entry.get("contributions", {}).get("nodes", [])
            yield entry["repository"], sum(day["commitCount"] for day in days)


def repository_details(public_ids):
    ids = sorted(public_ids)
    for index in range(0, len(ids), PAGE_SIZE):
        batch = ids[index:index + PAGE_SIZE]
        data = github_query(
            f"query($ids: [ID!]!) {{ nodes(ids: $ids) {{ ... on Repository {{ {REPO_DETAILS} }} }} }}",
            {"ids": batch},
        )
        nodes = data["nodes"]
        if len(nodes) != len(batch):
            raise RuntimeError("GitHub returned an incomplete repository batch.")
        # A repository can become inaccessible or change visibility between requests.
        yield from (repo for repo in nodes if repo and repo.get("visibility") == "PUBLIC")


def public_repositories():
    own = pages("repositories", ", privacy: PUBLIC, ownerAffiliations: OWNER", REPO_REF)
    recent = pages("repositoriesContributedTo", ", privacy: PUBLIC, includeUserRepositories: false", REPO_REF)
    discussions = pages("repositoryDiscussions", "", f"repository {{ {REPO_REF} }}")
    discussion_comments = pages("repositoryDiscussionComments", "", f"discussion {{ repository {{ {REPO_REF} }} }}")
    sources = (
        own,
        recent,
        (item["repository"] for item in discussions),
        (item["discussion"]["repository"] for item in discussion_comments if item["discussion"]),
    )
    public_ids = {
        repository["id"]
        for source in sources
        for repository in source
        if repository and repository["visibility"] == "PUBLIC"
    }
    commit_counts = Counter()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    years = user_query("contributionsCollection { contributionYears }")["contributionsCollection"]["contributionYears"]
    for year in sorted(set(years) | {now.year}):
        start = datetime(year, 1, 1, tzinfo=timezone.utc)
        end = min(datetime(year + 1, 1, 1, tzinfo=timezone.utc) - timedelta(seconds=1), now)
        for repository, commits in history(start, end):
            if repository and repository["visibility"] == "PUBLIC":
                public_ids.add(repository["id"])
                commit_counts[repository["id"]] += commits
    projects = {repo["id"]: repo for repo in repository_details(public_ids)}
    return projects, commit_counts


def card(title, description, height, content):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="380" height="{height}" viewBox="0 0 380 {height}" role="img" aria-labelledby="title desc">
  <title id="title">{escape(title)}</title>
  <desc id="desc">{escape(description)}</desc>
  <rect x=".5" y=".5" width="379" height="{height - 1}" rx="12" fill="#141321" stroke="#37304b"/>
  <g font-family="system-ui, sans-serif">
    <text x="21" y="32" font-size="19" font-weight="700" fill="#f2ecff">{escape(title)}</text>
    <text x="21" y="53" font-size="12" fill="#bab3cd">My public projects and collaborations on GitHub</text>
    {content}
  </g>
</svg>
"""


def project_card(projects):
    organisations = {repo["owner"]["login"] for repo in projects if repo["owner"]["__typename"] == "Organization"}
    own = sum(repo["owner"]["login"].casefold() == LOGIN.casefold() for repo in projects)
    org_repos = sum(repo["owner"]["__typename"] == "Organization" for repo in projects)
    metrics = [
        ("Public repositories", len(projects)),
        ("My repositories", own),
        ("Organization repositories", org_repos),
        ("Other collaborators' repositories", len(projects) - own - org_repos),
        ("Organizations with contributions", len(organisations)),
    ]
    rows = []
    for index, (label, value) in enumerate(metrics):
        y = 90 + index * 30
        rows.append(f'<text x="22" y="{y}" font-size="14" fill="#ded9e9">{escape(label)}</text>'
                    f'<text x="355" y="{y}" text-anchor="end" font-size="17" font-weight="650" fill="#03d8f3">{value}</text>')
    description = ". ".join(f"{value} {label.lower()}" for label, value in metrics)
    return card("Repository Scope", description, 246, "\n    ".join(rows))


def language_card(title, counts, colors, unit, description):
    ranking = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    rows = ranking[:5]
    chart_total = sum(count for _, count in rows)
    legend = []
    segments = []
    offset = 0
    circumference = tau * 47
    for index, (name, count) in enumerate(rows):
        y = 65 + index * 20
        color = colors.get(name, "")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = "#ab93ef"
        share = count * circumference / chart_total
        visible = max(share - 1.5, share * 0.8)
        segments.append(
            f'<circle cx="230" cy="120" r="47" stroke="{color}" '
            f'stroke-dasharray="{visible:.3f} {circumference - visible:.3f}" stroke-dashoffset="{-offset:.3f}"/>'
        )
        legend.append(f'<rect x="41" y="{y - 7}" width="11" height="11" fill="{color}"/>'
                      f'<text x="57" y="{y + 4}">{escape(name)}</text>')
        offset += share
    total = sum(counts.values())
    footer = f"Top {len(rows)} shown · {chart_total:,} of {total:,} {unit}" if rows else f"No classified {unit} found."
    description += " " + footer + " " + ". ".join(f"{name}: {count}" for name, count in ranking)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="340" height="200" viewBox="0 0 340 200" role="img" aria-labelledby="title desc">
  <title id="title">{escape(title)}</title>
  <desc id="desc">{escape(description)}</desc>
  <rect width="340" height="200" rx="6" fill="#141321"/>
  <g font-family="Arial, sans-serif">
    <text x="22" y="35" font-size="18" fill="#ff537f">{escape(title)}</text>
    <g font-size="14" fill="#03d8f3">{"".join(legend)}</g>
    <text x="22" y="189" font-size="11" fill="#c2b9d5">{escape(footer)}</text>
  </g>
  <g fill="none" stroke-width="23" transform="rotate(-90 230 120)">{"".join(segments)}</g>
</svg>
"""


def main():
    projects, commit_counts = public_repositories()
    if not projects:
        raise RuntimeError("No public repositories found.")
    by_repo = Counter()
    by_commit = Counter()
    colors = {}
    for repo_id, repository in projects.items():
        language = repository["primaryLanguage"]
        if language is None:
            continue
        name = language["name"]
        colors[name] = language["color"] or ""
        by_repo[name] += 1
        if commit_counts[repo_id]:
            by_commit[name] += commit_counts[repo_id]
    assets = Path(__file__).resolve().parents[1] / "assets"
    (assets / "github-repositories.svg").write_text(project_card(projects.values()), encoding="utf-8")
    (assets / "github-languages.svg").write_text(language_card(
        "Repositories by Primary Language", by_repo, colors, "repositories",
        f"Top five primary languages across {sum(by_repo.values())} classified public repositories, including organizations.",
    ), encoding="utf-8")
    (assets / "github-commit-languages.svg").write_text(language_card(
        "Commits by Repository Language", by_commit, colors, "commits",
        f"{sum(by_commit.values()):,} GitHub-attributed commits grouped by the primary language of each public repository, including organizations.",
    ), encoding="utf-8")


if __name__ == "__main__":
    main()
