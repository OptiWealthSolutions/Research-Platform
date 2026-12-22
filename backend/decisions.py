"""Rattrapage des décisions de politique monétaire que les flux ont laissé passer.

Les flux de la RBA et de la BCE ne portent que les derniers éléments : une machine éteinte quelques jours perd le
communiqué. Une fois par jour, les listes officielles de l'année sont relues et ce qui manque est ajouté :
RBA (communiqués du Monetary Policy Board), BCE (décisions, déclarations avec questions-réponses), Fed (transcription de
la conférence de presse, dont l'adresse suit la date du communiqué). La BoJ ne publie sa conférence qu'en japonais.

Les pages de la BCE ne donnent que le jour : la précision enregistrée est « date »."""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .models import Paper
from .timeutil import utcnow

SINCE_DAYS = 120
RBA = "https://www.rba.gov.au"
ECB = "https://www.ecb.europa.eu"
FED_PDF = "https://www.federalreserve.gov/mediacenter/files/FOMCpresconf{d}.pdf"
_RBA_ITEM = re.compile(r"<!--\s*Media Release - (\d{1,2} \w+ \d{4})(?:, (\d{2}:\d{2}))? - .*?-->.*?"
                       r'href="(/media-releases/\d{4}/mr-[\d-]+\.html)".*?itemprop="headline">(.*?)</span>', re.S)
# la date vient de l'adresse du document : dans la page, elle est séparée du lien et peut être celle du voisin
_ECB_ITEM = re.compile(r'<a href="([^"]+/ecb\.(?:mp|is)(\d{6})[^"]*\.en\.html)"[^>]*>(.*?)</a>', re.S)


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def parse_rba(page: str) -> list[dict]:
    """Décisions du Monetary Policy Board de la liste annuelle ; heure de Sydney → UTC. Pur."""
    out = []
    for day, hour, href, title in _RBA_ITEM.findall(page):
        title = _text(title)
        if "monetary policy decision" not in title.lower():
            continue
        at = datetime.strptime(f"{day} {hour or '00:00'}", "%d %B %Y %H:%M")
        if hour:
            at = at.replace(tzinfo=ZoneInfo("Australia/Sydney")).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
        out.append({"source": "RBA Media Releases", "title": title, "at": at, "precision": "datetime" if hour else "date",
                    "url": RBA + href, "pdf": None})
    return out


def parse_ecb(page: str) -> list[dict]:
    """Décisions ou déclarations de politique monétaire d'une liste annuelle de la BCE. Pur."""
    return [{"source": "ECB Press", "title": _text(t), "at": datetime.strptime(d, "%y%m%d"), "precision": "date",
             "url": ECB + href, "pdf": None} for href, d, t in _ECB_ITEM.findall(page) if "onetary policy" in _text(t)]


def fed_transcripts(urls: list[str]) -> list[dict]:
    """Adresse attendue de la transcription de chaque conférence, d'après les communiqués du FOMC en base. Pur."""
    days = sorted({m.group(1) for u in urls if (m := re.search(r"/monetary(\d{8})a\.htm", u or ""))})
    return [{"source": "Fed Press", "title": f"Transcript of the FOMC press conference, {datetime.strptime(d, '%Y%m%d'):%B %-d, %Y}",
             "at": datetime.strptime(d, "%Y%m%d"), "precision": "date", "url": FED_PDF.format(d=d), "pdf": FED_PDF.format(d=d)}
            for d in days]


def _key(url: str | None) -> str:
    return re.sub(r"(?<!:)/{2,}", "/", url or "")


def missing(db, items: list[dict], since: datetime) -> list[dict]:
    have = {_key(u) for (u,) in db.query(Paper.source_url).filter(
        Paper.source.in_({i["source"] for i in items}), Paper.published_date >= since - timedelta(days=2))}
    return [i for i in items if i["at"] >= since and _key(i["url"]) not in have]


def collect(db, get, now: datetime | None = None) -> tuple[list[dict], list[str]]:
    """(manquants, erreurs). `get(url)` rend une réponse HTTP. Une source en panne ne bloque pas les autres."""
    now = now or utcnow()
    since, out, errors = now - timedelta(days=SINCE_DAYS), [], []
    pages = [(f"{RBA}/media-releases/{y}/", parse_rba) for y in {since.year, now.year}]
    pages += [(f"{ECB}/press/{p}/{y}/html/index_include.en.html", parse_ecb) for y in {since.year, now.year}
              for p in ("govcdec/mopo", "press_conference/monetary-policy-statement")]
    for url, parse in pages:
        try:
            r = get(url)
            if r.status_code == 404 and str(now.year) in url and now.month == 1:
                continue  # la page de l'année n'est pas encore ouverte
            r.raise_for_status()
            items = parse(r.text)
            if not items and now.month > 3:
                raise ValueError("aucune décision lue, la page a changé")
            out += missing(db, items, since) if items else []
        except Exception as e:
            errors.append(f"{url} : {type(e).__name__}: {e}"[:200])
    fomc = [u for (u,) in db.query(Paper.source_url).filter(Paper.source.in_(("Fed Press", "Fed Monetary Policy")),
                                                            Paper.published_date >= since)]
    for i in missing(db, fed_transcripts(fomc), since) if fomc else []:
        try:
            r = get(i["url"])
            if r.status_code == 200 and r.content[:4] == b"%PDF":  # absente les premiers jours : reprise le lendemain
                out.append(i)
        except Exception as e:
            errors.append(f"{i['url']} : {type(e).__name__}: {e}"[:200])
    return out, errors
