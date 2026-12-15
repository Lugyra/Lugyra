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

    def semanas(self):
        if not 360 <= len(self.fechas) <= 370 or self.fechas.keys() - self.conteos.keys():
            raise ValueError("El calendario público llegó incompleto o cambió de formato.")
        weeks = defaultdict(int)
        for identifier, day in self.fechas.items():
            sunday = day - timedelta(days=(day.weekday() + 1) % 7)
            weeks[sunday] += self.conteos[identifier]
        return sorted(weeks.items())


def grafico(weeks):
    width, height = 960, 240
    left, right, top, bottom = 40, 920, 83, 188
    maximum = max(1, *(value for _, value in weeks))
    points = [
        (left + index * (right - left) / (len(weeks) - 1), bottom - count * (bottom - top) / maximum)
        for index, (_, count) in enumerate(weeks)
    ]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    total = f"{sum(count for _, count in weeks):,}".replace(",", " ")
    months = "ene feb mar abr may jun jul ago sep oct nov dic".split()
    labels = []
    for index in range(0, len(weeks), 9):
        day = weeks[index][0]
        x = points[index][0]
        label = f"{months[day.month - 1]} {str(day.year)[-2:]}"
        labels.append(f'<text x="{x:.1f}" y="216">{label}</text>')
    grid = "".join(
        f'<path d="M{left} {y}H{right}" stroke="#253656"/>' for y in (83, 118, 153, 188)
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
  <title id="title">Actividad semanal en GitHub</title>
  <desc id="desc">{total} contribuciones visibles en el calendario público de los últimos doce meses.</desc>
  <defs>
    <linearGradient id="fill" x2="0" y2="1">
      <stop stop-color="#60a5fa" stop-opacity=".42"/>
      <stop offset="1" stop-color="#60a5fa" stop-opacity=".03"/>
    </linearGradient>
  </defs>
  <rect width="960" height="240" rx="14" fill="#0b1120"/>
  <text x="40" y="35" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="21" font-weight="700">{total} contribuciones</text>
  <text x="40" y="58" fill="#aabbd4" font-family="system-ui, sans-serif" font-size="13">Últimos 12 meses · actividad agrupada por semana</text>
  {grid}
  <polygon points="{left},{bottom} {line} {right},{bottom}" fill="url(#fill)"/>
  <polyline points="{line}" fill="none" stroke="#93c5fd" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>
  <g fill="#aabbd4" font-family="system-ui, sans-serif" font-size="13">{"".join(labels)}</g>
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
    output.write_text(grafico(parser.semanas()), encoding="utf-8")


if __name__ == "__main__":
    main()
