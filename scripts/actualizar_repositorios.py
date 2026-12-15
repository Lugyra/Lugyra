from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
import json
from math import tau
from pathlib import Path
import re
import subprocess


LOGIN = "Luis-Angel-G"
REPO = "nameWithOwner isPrivate owner { login __typename } primaryLanguage { name color }"
CONTRIBUTIONS = (
    "commitContributionsByRepository",
    "issueContributionsByRepository",
    "pullRequestContributionsByRepository",
    "pullRequestReviewContributionsByRepository",
)


def user_query(fields, variables="", **values):
    response = subprocess.run(
        ["gh", "api", "graphql", "--input", "-"],
        input=json.dumps({
            "query": f"query($login: String!{variables}) {{ user(login: $login) {{ {fields} }} }}",
            "variables": {"login": LOGIN, **values},
        }),
        text=True,
        capture_output=True,
        check=False,
    )
    if response.returncode:
        raise RuntimeError(response.stderr.strip() or "GitHub GraphQL request failed.")
    data = json.loads(response.stdout)
    if data.get("errors") or not data.get("data", {}).get("user"):
        raise RuntimeError("GitHub returned incomplete profile data.")
    return data["data"]["user"]


def pages(field, arguments, selection):
    cursor = None
    while True:
        page = user_query(
            f"""{field}(first: 100, after: $cursor {arguments}) {{
              nodes {{ {selection} }}
              pageInfo {{ hasNextPage endCursor }}
            }}""",
            ", $cursor: String",
            cursor=cursor,
        )[field]
        yield from page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return
        cursor = page["pageInfo"]["endCursor"]


def history(start, end):
    # Split busy date ranges when GitHub caps repositories or days with commits.
    fields = " ".join(
        f"{field}(maxRepositories: 100) {{ repository {{ {REPO} }} "
        + ("contributions(first: 100) { nodes { commitCount } pageInfo { hasNextPage } } "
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
    if any(len(group) == 100 for group in collection.values()) or any(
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


def public_repositories():
    own = pages("repositories", ", privacy: PUBLIC, ownerAffiliations: OWNER", REPO)
    recent = pages("repositoriesContributedTo", ", privacy: PUBLIC, includeUserRepositories: false", REPO)
    discussions = pages("repositoryDiscussions", "", f"repository {{ {REPO} }}")
    discussion_comments = pages("repositoryDiscussionComments", "", f"discussion {{ repository {{ {REPO} }} }}")
    sources = [own, recent, (item["repository"] for item in discussions),
               (item["discussion"]["repository"] for item in discussion_comments if item["discussion"])]
    projects = {
        repository["nameWithOwner"].casefold(): repository
        for source in sources
        for repository in source
        if repository and not repository["isPrivate"]
    }
    commit_counts = Counter()
    now = datetime.now(timezone.utc)
    years = user_query("contributionsCollection { contributionYears }")["contributionsCollection"]["contributionYears"]
    for year in sorted(set(years) | {now.year}):
        start = datetime(year, 1, 1, tzinfo=timezone.utc)
        end = min(datetime(year + 1, 1, 1, tzinfo=timezone.utc) - timedelta(seconds=1), now)
        for repository, commits in history(start, end):
            if repository and not repository["isPrivate"]:
                name = repository["nameWithOwner"].casefold()
                projects[name] = repository
                commit_counts[name] += commits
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


def language_card(title, counts, colors, description):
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
    description += " " + ". ".join(f"{name}: {count}" for name, count in ranking)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="340" height="200" viewBox="0 0 340 200" role="img" aria-labelledby="title desc">
  <title id="title">{escape(title)}</title>
  <desc id="desc">{escape(description)}</desc>
  <rect width="340" height="200" rx="6" fill="#141321"/>
  <g font-family="Arial, sans-serif">
    <text x="30" y="40" font-size="22" fill="#ff0055">{escape(title)}</text>
    <g font-size="14" fill="#03d8f3">{"".join(legend)}</g>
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
    for slug, repository in projects.items():
        language = repository["primaryLanguage"]
        if language is None:
            continue
        name = language["name"]
        colors[name] = language["color"] or ""
        by_repo[name] += 1
        if commit_counts[slug]:
            by_commit[name] += commit_counts[slug]
    assets = Path(__file__).resolve().parents[1] / "assets"
    (assets / "github-repositories.svg").write_text(project_card(projects.values()), encoding="utf-8")
    (assets / "github-languages.svg").write_text(language_card(
        "Top Languages by Repo", by_repo, colors,
        f"Top five primary languages across {sum(by_repo.values())} classified public repositories, including organizations.",
    ), encoding="utf-8")
    (assets / "github-commit-languages.svg").write_text(language_card(
        "Top Languages by Commit", by_commit, colors,
        f"{sum(by_commit.values()):,} GitHub-attributed commits grouped by the primary language of each public repository, including organizations.",
    ), encoding="utf-8")


if __name__ == "__main__":
    main()
