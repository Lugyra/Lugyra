from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen


class CalendarioPublico(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fechas = {}
        self.conteos = {}
        self.tooltip = None
        self.tooltip_text = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "td" and "data-date" in attributes and "id" in attributes:
            identifier = attributes["id"]
            if identifier in self.fechas:
                raise ValueError("Duplicate day cell in GitHub's contribution calendar.")
            self.fechas[identifier] = date.fromisoformat(attributes["data-date"])
        if tag == "tool-tip":
            self.tooltip = attributes.get("for")
            self.tooltip_text = []

    def handle_endtag(self, tag):
        if tag == "tool-tip" and self.tooltip:
            text = " ".join("".join(self.tooltip_text).split())
            label = re.match(r"(No|[\d,]+) contributions? on\b", text)
            if label:
                count = label.group(1)
                value = 0 if count == "No" else int(count.replace(",", ""))
                if self.tooltip in self.conteos and self.conteos[self.tooltip] != value:
                    raise ValueError("Conflicting counts in GitHub's contribution calendar.")
                self.conteos[self.tooltip] = value
            self.tooltip = None

    def handle_data(self, data):
        if self.tooltip:
            self.tooltip_text.append(data)

    def dias(self):
        if not 360 <= len(self.fechas) <= 370 or self.fechas.keys() - self.conteos.keys():
            raise ValueError("GitHub's public contribution calendar is incomplete or has changed format.")
        days = {day: self.conteos[identifier] for identifier, day in self.fechas.items()}
        if len(days) != len(self.fechas) or (max(days) - min(days)).days != len(days) - 1:
            raise ValueError("GitHub's contribution calendar contains duplicate or missing dates.")
        return days


def grafico(days):
    first = min(days)
    first_sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    number_of_weeks = (max(days) - first_sunday).days // 7 + 1
    step_x = 868 / (number_of_weeks - 1)
    palette = ["#25263b", "#244966", "#24749a", "#32b4cf", "#73f5e8"]
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    weekly = defaultdict(int)
    cells = []
    labels = []
    for day, count in sorted(days.items()):
        week, weekday = divmod((day - first_sunday).days, 7)
        weekly[week] += count
        x, y = 38 + week * step_x, 107 + weekday * 14
        level = sum(count >= threshold for threshold in (1, 4, 9, 20))
        cells.append(f'<rect x="{x:.1f}" y="{y}" width="11" height="11" rx="2" fill="{palette[level]}"/>')
        if day.day == 1:
            labels.append(f'<text x="{min(x, 896):.1f}" y="96">{months[day.month - 1]}</text>')
    total = f"{sum(days.values()):,}"
    active = sum(count > 0 for count in days.values())
    best = max(weekly.values())
    legend = "".join(
        f'<rect x="{827 + index * 14}" y="213" width="10" height="10" rx="2" fill="{color}"/>'
        for index, color in enumerate(palette)
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="244" viewBox="0 0 960 244" role="img" aria-labelledby="title desc">
  <title id="title">Twelve months of GitHub activity</title>
  <desc id="desc">{total} visible contributions across {active} active days. The busiest week had {best} contributions.</desc>
  <defs>
    <linearGradient id="background">
      <stop stop-color="#141321"/>
      <stop offset="1" stop-color="#1f1930"/>
    </linearGradient>
  </defs>
  <rect x="0.5" y="0.5" width="959" height="243" rx="13" fill="url(#background)" stroke="#37304b"/>
  <g font-family="system-ui, sans-serif">
    <g fill="#97ecf4" font-size="26" font-weight="700">
      <text x="38" y="42">{total}</text>
      <text x="271" y="42">{active}</text>
      <text x="484" y="42">{best}</text>
    </g>
    <g fill="#c2b9d5" font-size="13">
      <text x="38" y="62">Visible contributions</text>
      <text x="271" y="62">Active days</text>
      <text x="484" y="62">Contributions in the busiest week</text>
    </g>
    <g fill="#c2b9d5" font-size="12">
      {"".join(labels)}
      <text x="38" y="223">Public GitHub calendar · last 12 months</text>
      <text x="785" y="222">Less</text><text x="898" y="222">More</text>
    </g>
  </g>
  {"".join(cells)}
  {legend}
</svg>
"""


def main():
    if len(sys.argv) == 2:
        html = Path(sys.argv[1]).read_text(encoding="utf-8")
    else:
        request = Request(
            "https://github.com/users/Luis-Angel-G/contributions",
            headers={"Accept-Language": "en-US", "User-Agent": "Luis-Angel-G profile calendar"},
        )
        with urlopen(request, timeout=20) as response:
            html = response.read().decode("utf-8")
    parser = CalendarioPublico()
    parser.feed(html)
    parser.close()
    days = parser.dias()
    if len(sys.argv) != 2 and not -1 <= (datetime.now(timezone.utc).date() - max(days)).days <= 2:
        raise ValueError("GitHub's public contribution calendar is out of date.")
    output = Path(__file__).resolve().parents[1] / "assets" / "actividad.svg"
    output.write_text(grafico(days), encoding="utf-8")


if __name__ == "__main__":
    main()
