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
HOUR = timedelta(hours=1)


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
    # GitHub caps each list at 100 repositories. Split busy periods to avoid truncation.
    fields = " ".join(f"{field}(maxRepositories: 100) {{ repository {{ {REPO} }} }}" for field in CONTRIBUTIONS)
    collection = user_query(
        f"contributionsCollection(from: $start, to: $end) {{ {fields} }}",
        ", $start: DateTime!, $end: DateTime!",
        start=start.isoformat(),
        end=end.isoformat(),
    )["contributionsCollection"]
    if any(len(group) == 100 for group in collection.values()):
        if end - start <= HOUR:
            raise RuntimeError("GitHub's contribution limit was reached within one hour.")
        midpoint = start + (end - start) // 2
        yield from history(start, midpoint)
        yield from history(midpoint, end)
        return
    for group in collection.values():
        yield from (entry["repository"] for entry in group)


def public_repositories():
    own = pages("repositories", ", privacy: PUBLIC, ownerAffiliations: OWNER", REPO)
    recent = pages("repositoriesContributedTo", ", privacy: PUBLIC, includeUserRepositories: false", REPO)
    discussions = pages("repositoryDiscussions", "", f"repository {{ {REPO} }}")
    discussion_comments = pages("repositoryDiscussionComments", "", f"discussion {{ repository {{ {REPO} }} }}")
    sources = [own, recent, (item["repository"] for item in discussions),
               (item["discussion"]["repository"] for item in discussion_comments if item["discussion"])]
    now = datetime.now(timezone.utc)
    years = user_query("contributionsCollection { contributionYears }")["contributionsCollection"]["contributionYears"]
    for year in sorted(set(years) | {now.year}):
        start = datetime(year, 1, 1, tzinfo=timezone.utc)
        end = min(datetime(year + 1, 1, 1, tzinfo=timezone.utc) - timedelta(seconds=1), now)
        sources.append(history(start, end))
    return {
        repository["nameWithOwner"].casefold(): repository
        for source in sources
        for repository in source
        if repository and not repository["isPrivate"]
    }.values()


def card(title, description, height, content):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="380" height="{height}" viewBox="0 0 380 {height}" role="img" aria-labelledby="title desc">
  <title id="title">{escape(title)}</title>
  <desc id="desc">{escape(description)}</desc>
  <rect x=".5" y=".5" width="379" height="{height - 1}" rx="12" fill="#171a2d" stroke="#41395c"/>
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
                    f'<text x="355" y="{y}" text-anchor="end" font-size="17" font-weight="650" fill="#cfbbff">{value}</text>')
    description = ". ".join(f"{value} {label.lower()}" for label, value in metrics)
    return card("Repository Scope", description, 246, "\n    ".join(rows))


def language_card(projects):
    preferred = [repo["primaryLanguage"] for repo in projects if repo["primaryLanguage"]]
    counts = Counter(language["name"] for language in preferred)
    colors = {language["name"]: language["color"] or "" for language in preferred}
    ranking = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    rows = ranking[:5]
    remaining = sum(count for _, count in ranking[5:])
    if remaining:
        rows.append(("Other", remaining))
    legend = []
    segments = []
    offset = 0
    circumference = tau * 47
    for index, (name, count) in enumerate(rows):
        y = 65 + index * 20
        color = colors.get(name, "")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = "#ab93ef"
        share = count * circumference / len(preferred)
        visible = max(share - 1.5, share * 0.8)
        segments.append(
            f'<circle cx="230" cy="120" r="47" stroke="{color}" '
            f'stroke-dasharray="{visible:.3f} {circumference - visible:.3f}" stroke-dashoffset="{-offset:.3f}"/>'
        )
        legend.append(f'<rect x="41" y="{y - 7}" width="11" height="11" fill="{color}"/>'
                      f'<text x="57" y="{y + 4}">{escape(name)}</text>')
        offset += share
    description = (
        f"Primary languages across {len(preferred)} classified public repositories, including organizations. "
        + ". ".join(f"{name}: {count}" for name, count in rows)
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="340" height="200" viewBox="0 0 340 200" role="img" aria-labelledby="title desc">
  <title id="title">Top Languages by Repo</title>
  <desc id="desc">{escape(description)}</desc>
  <rect width="340" height="200" rx="6" fill="#1a1b27"/>
  <g font-family="Arial, sans-serif">
    <text x="30" y="40" font-size="22" fill="#70a5fd">Top Languages by Repo</text>
    <g font-size="14" fill="#38bdae">{"".join(legend)}</g>
  </g>
  <g fill="none" stroke-width="23" transform="rotate(-90 230 120)">{"".join(segments)}</g>
</svg>
"""


def main():
    projects = list(public_repositories())
    if not projects:
        raise RuntimeError("No public repositories found.")
    assets = Path(__file__).resolve().parents[1] / "assets"
    (assets / "github-repositories.svg").write_text(project_card(projects), encoding="utf-8")
    (assets / "github-languages.svg").write_text(language_card(projects), encoding="utf-8")


if __name__ == "__main__":
    main()
