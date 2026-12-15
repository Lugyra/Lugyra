from collections import defaultdict
from datetime import date, timedelta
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

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "td" and "data-date" in attributes and "id" in attributes:
            self.fechas[attributes["id"]] = date.fromisoformat(attributes["data-date"])
        if tag == "tool-tip":
            self.tooltip = attributes.get("for")

    def handle_endtag(self, tag):
        if tag == "tool-tip":
            self.tooltip = None

    def handle_data(self, data):
        if self.tooltip:
            label = re.match(r"(No|[\d,]+) contributions? on\b", data.strip())
            if label:
                count = label.group(1)
                self.conteos[self.tooltip] = 0 if count == "No" else int(count.replace(",", ""))

    def dias(self):
        if not 360 <= len(self.fechas) <= 370 or self.fechas.keys() - self.conteos.keys():
            raise ValueError("El calendario público llegó incompleto o cambió de formato.")
        return {day: self.conteos[identifier] for identifier, day in self.fechas.items()}


def grafico(days):
    first = min(days)
    first_sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    number_of_weeks = (max(days) - first_sunday).days // 7 + 1
    step_x = 868 / (number_of_weeks - 1)
    palette = ["#232942", "#4d3b7c", "#7754b3", "#a17cdd", "#d8bdff"]
    months = "ene feb mar abr may jun jul ago sep oct nov dic".split()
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
    total = f"{sum(days.values()):,}".replace(",", " ")
    active = sum(count > 0 for count in days.values())
    best = max(weekly.values())
    legend = "".join(
        f'<rect x="{827 + index * 14}" y="213" width="10" height="10" rx="2" fill="{color}"/>'
        for index, color in enumerate(palette)
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="244" viewBox="0 0 960 244" role="img" aria-labelledby="title desc">
  <title id="title">Doce meses de actividad en GitHub</title>
  <desc id="desc">{total} contribuciones visibles en {active} días. La semana más activa tuvo {best} contribuciones.</desc>
  <style>
    .highlight {{ animation: scan 3.5s ease-out 1; opacity: 0 }}
    @keyframes scan {{ 10% {{ opacity: .8 }} 85% {{ opacity: .6 }} 100% {{ transform: translateX(893px); opacity: 0 }} }}
    @media (prefers-reduced-motion: reduce) {{ .highlight {{ animation: none }} }}
  </style>
  <defs>
    <linearGradient id="background">
      <stop stop-color="#15172b"/>
      <stop offset="1" stop-color="#211a38"/>
    </linearGradient>
    <linearGradient id="light" x1="0" x2="100%">
      <stop stop-color="#a78bfa" stop-opacity="0"/>
      <stop offset="1" stop-color="#ddd6fe" stop-opacity=".28"/>
    </linearGradient>
    <clipPath id="calendar"><rect x="38" y="107" width="879" height="95"/></clipPath>
  </defs>
  <rect x="0.5" y="0.5" width="959" height="243" rx="13" fill="url(#background)" stroke="#44365e"/>
  <g font-family="system-ui, sans-serif">
    <g fill="#f2ecff" font-size="26" font-weight="700">
      <text x="38" y="42">{total}</text>
      <text x="271" y="42">{active}</text>
      <text x="484" y="42">{best}</text>
    </g>
    <g fill="#c2b9d5" font-size="13">
      <text x="38" y="62">Contribuciones visibles</text>
      <text x="271" y="62">Días activos</text>
      <text x="484" y="62">Contribuciones en la mejor semana</text>
    </g>
    <g fill="#c2b9d5" font-size="12">
      {"".join(labels)}
      <text x="38" y="223">Calendario público de GitHub · últimos 12 meses</text>
      <text x="785" y="222">Menos</text><text x="898" y="222">Más</text>
    </g>
  </g>
  {"".join(cells)}
  <g clip-path="url(#calendar)"><rect class="highlight" x="16" y="107" width="35" height="95" fill="url(#light)"/></g>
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
    output = Path(__file__).resolve().parents[1] / "assets" / "actividad.svg"
    output.write_text(grafico(parser.dias()), encoding="utf-8")


if __name__ == "__main__":
    main()
