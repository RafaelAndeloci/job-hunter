"""Coleta vagas dos sites de carreiras das empresas.

Greenhouse, Lever, Ashby e SmartRecruiters: APIs públicas de vagas.
Gupy: páginas de carreiras públicas <empresa>.gupy.io (dados embutidos no HTML).

Essas APIs são os próprios endpoints que alimentam as páginas de carreiras das
empresas: são públicas, não exigem login e trazem a data de publicação, o que
permite filtrar só as vagas da semana sem raspar HTML.
"""
from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

UA = "Mozilla/5.0 (job-hunter personal script)"
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


def _get(url: str, timeout: int = 45):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _strip_html(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _iso(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


# Pré-filtro de título para fontes em que a descrição exige 1 requisição por vaga.
TECH_TITLE = re.compile(r"desenvolv|developer|engenheir|engineer|software|front|full.?stack|back.?end|\bweb\b|"
                        r"programador|react|node|\.net|typescript|javascript|\bdev\b", re.I)
DETAIL_MAX_AGE_DAYS = 31  # >= premium_max_age_days


def _recent(iso: str | None, days: int = DETAIL_MAX_AGE_DAYS) -> bool:
    if not iso:
        return False
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).days <= days


def _next_data(url: str) -> dict:
    """Lê o JSON que páginas Next.js embutem no HTML (<script id="__NEXT_DATA__">)."""
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=30) as r:
        page = r.read().decode("utf-8")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        raise ValueError("página sem __NEXT_DATA__")
    return json.loads(m.group(1))


def fetch_greenhouse(slug: str) -> list[dict]:
    data = _get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
    jobs = []
    for j in data.get("jobs", []):
        jobs.append({
            "id": f"greenhouse:{slug}:{j['id']}",
            "ats": "greenhouse",
            "company": j.get("company_name") or slug,
            "title": j.get("title", ""),
            "location": (j.get("location") or {}).get("name", ""),
            "posted_at": _iso(j.get("first_published")) or _iso(j.get("updated_at")),
            "url": j.get("absolute_url"),
            "apply_url": j.get("absolute_url"),
            "description": _strip_html(j.get("content", "")),
        })
    return jobs


def fetch_lever(slug: str) -> list[dict]:
    data = _get(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    jobs = []
    for j in data:
        cats = j.get("categories") or {}
        lists = " ".join(f"{l.get('text','')} {_strip_html(l.get('content',''))}" for l in j.get("lists", []))
        created = j.get("createdAt")
        jobs.append({
            "id": f"lever:{slug}:{j['id']}",
            "ats": "lever",
            "company": slug,
            "title": j.get("text", ""),
            "location": " / ".join(filter(None, [cats.get("location"), j.get("workplaceType")])),
            "posted_at": datetime.fromtimestamp(created / 1000, timezone.utc).isoformat() if created else None,
            "url": j.get("hostedUrl"),
            "apply_url": j.get("applyUrl") or (j.get("hostedUrl", "") + "/apply"),
            "description": f"{j.get('descriptionPlain','')} {lists} {j.get('additionalPlain','')}".strip(),
        })
    return jobs


def fetch_ashby(slug: str) -> list[dict]:
    data = _get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        loc = j.get("location") or ""
        if j.get("isRemote"):
            loc = f"{loc} / Remote"
        url = j.get("jobUrl")
        jobs.append({
            "id": f"ashby:{slug}:{j['id']}",
            "ats": "ashby",
            "company": slug,
            "title": j.get("title", ""),
            "location": loc,
            "posted_at": _iso(j.get("publishedAt")),
            "url": url,
            "apply_url": j.get("applyUrl") or (f"{url}/application" if url else None),
            "description": j.get("descriptionPlain") or _strip_html(j.get("descriptionHtml", "")),
        })
    return jobs


def fetch_gupy(slug: str) -> list[dict]:
    """Página de carreiras <slug>.gupy.io. A lista não traz data nem descrição, então
    só as vagas com título de tecnologia têm a página de detalhe consultada.

    A candidatura na Gupy exige login de candidato: o robô só abre a vaga e você
    clica em "Candidatar-se" (seu perfil Gupy já traz seus dados).
    """
    listing = _next_data(f"https://{slug}.gupy.io/")["props"]["pageProps"].get("jobs") or []
    wanted = [j for j in listing if TECH_TITLE.search(j.get("title", ""))]

    def detail(item):
        try:
            j = _next_data(f"https://{slug}.gupy.io/jobs/{item['id']}")["props"]["pageProps"]["job"]
        except Exception:
            return None
        mode = {"remote": "Remoto", "hybrid": "Híbrido", "on-site": "Presencial"}.get((j.get("workplaceType") or "").lower(), "")
        place = ", ".join(filter(None, [j.get("addressCity"), j.get("addressStateShortName") or j.get("addressCountry")]))
        url = f"https://{slug}.gupy.io/jobs/{item['id']}"
        text = " ".join(_strip_html(j.get(k) or "") for k in ("description", "responsibilities", "prerequisites", "relevantExperiences"))
        return {
            "id": f"gupy:{slug}:{item['id']}",
            "ats": "gupy",
            "company": (j.get("careerPage") or {}).get("name") or slug,
            "title": j.get("name") or item.get("title", ""),
            "location": " / ".join(filter(None, [place, mode])),
            "posted_at": _iso(j.get("publishedAt")),
            "url": url,
            "apply_url": url,
            "description": text,
        }

    with ThreadPoolExecutor(max_workers=6) as ex:
        return [j for j in ex.map(detail, wanted) if j]


def fetch_smartrecruiters(slug: str) -> list[dict]:
    """API pública de vagas do SmartRecruiters (Itaú, Serasa Experian, Wise...)."""
    base = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    items, offset = [], 0
    while True:
        page = _get(f"{base}?limit=100&offset={offset}")
        items += page.get("content") or []
        offset += 100
        if offset >= page.get("totalFound", 0) or offset >= 2000:
            break
    wanted = [p for p in items if TECH_TITLE.search(p.get("name", "")) and _recent(_iso(p.get("releasedDate")))]

    def detail(p):
        try:
            d = _get(f"{base}/{p['id']}")
        except Exception:
            return None
        loc = d.get("location") or {}
        where = ", ".join(x.strip() for x in (loc.get("fullLocation") or "").split(",") if x.strip()) \
            or ", ".join(filter(None, [loc.get("city"), loc.get("country", "").upper()]))
        if loc.get("remote"):
            where += " / Remote"
        elif loc.get("hybrid"):
            where += " / Hybrid"
        sections = (d.get("jobAd") or {}).get("sections") or {}
        text = " ".join(_strip_html((sections.get(k) or {}).get("text", ""))
                        for k in ("jobDescription", "qualifications", "additionalInformation"))
        url = d.get("postingUrl") or f"https://jobs.smartrecruiters.com/{slug}/{p['id']}"
        return {
            "id": f"smartrecruiters:{slug}:{p['id']}",
            "ats": "smartrecruiters",
            "company": (d.get("company") or {}).get("name") or slug,
            "title": d.get("name", ""),
            "location": where,
            "posted_at": _iso(d.get("releasedDate")),
            "url": url,
            "apply_url": d.get("applyUrl") or url,
            "description": text,
        }

    with ThreadPoolExecutor(max_workers=6) as ex:
        return [j for j in ex.map(detail, wanted) if j]


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby,
            "smartrecruiters": fetch_smartrecruiters, "gupy": fetch_gupy}

URL_PATTERNS = [
    ("greenhouse", r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)"),
    ("lever", r"jobs\.(?:eu\.)?lever\.co/([\w-]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([\w.-]+)"),
    ("smartrecruiters", r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)"),
    ("gupy", r"([\w-]+)\.gupy\.io"),
]


def parse_career_url(url: str) -> tuple[str, str] | None:
    for ats, pat in URL_PATTERNS:
        m = re.search(pat, url)
        if m:
            return ats, m.group(1)
    return None


def fetch_all(companies: dict[str, list[str]], workers: int = 12):
    """Retorna (vagas, erros). Erros não interrompem a coleta."""
    tasks = [(ats, slug) for ats, slugs in companies.items() if ats in FETCHERS for slug in (slugs or [])]
    jobs, errors = [], []

    def run(task):
        ats, slug = task
        try:
            return FETCHERS[ats](slug), None
        except urllib.error.HTTPError as e:
            return [], f"{ats}/{slug}: HTTP {e.code}"
        except Exception as e:  # rede, JSON inválido etc.
            return [], f"{ats}/{slug}: {type(e).__name__}: {e}"

    seen = set()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for result, err in ex.map(run, tasks):
            for j in result:
                if j["id"] not in seen:
                    seen.add(j["id"])
                    jobs.append(j)
            if err:
                errors.append(err)
    return jobs, errors
