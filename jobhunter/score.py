"""Pontua cada vaga (0–100) contra o perfil e explica o porquê."""
from __future__ import annotations

import re
from datetime import datetime, timezone

REMOTE_RE = r"remote|remoto|anywhere|home.?office|100%\s*(remote|remoto)"


def _any(patterns, text):
    return [p for p in patterns or [] if re.search(p, text or "", re.I)]


def age_days(job) -> float | None:
    if not job.get("posted_at"):
        return None
    posted = datetime.fromisoformat(job["posted_at"])
    return (datetime.now(timezone.utc) - posted).total_seconds() / 86400


def detect_lang(job: dict) -> str:
    """'pt' ou 'en', pelo vocabulário da vaga (para escolher currículo e carta)."""
    t = f" {job.get('title','')} {job.get('description','')[:3000]} ".lower()
    pt = len(re.findall(r"\b(de|para|com|você|vaga|experiência|conhecimento|desenvolvimento|requisitos|benefícios)\b", t))
    en = len(re.findall(r"\b(the|and|you|with|experience|knowledge|requirements|benefits|we|our)\b", t))
    return "pt" if pt > en else "en"


def location_check(job: dict, search: dict) -> tuple[int, str] | None:
    """Regras: remoto (sem restrição de país incompatível) ou cidade aceita = ok;
    cidades 'premium' (SP/Campinas) só para empresas da lista premium."""
    loc, title = job.get("location", ""), job.get("title", "")
    if re.search(REMOTE_RE, f"{loc} {title}", re.I) and search.get("accept_remote", True):
        # O que sobra depois de tirar "Remote" é a restrição de região (ex.: "Remote - US").
        rest = re.sub(rf"{REMOTE_RE}|hybrid|h[ií]brido|\(hq\)|[\s,/|()\-–]+", " ", loc, flags=re.I).strip()
        if not rest or _any(search.get("remote_include_regions"), loc):
            return 10, "remoto"
        # remoto, mas restrito a outra região: segue para as regras de cidade abaixo
    if _any(search.get("locations"), loc):
        return 10, f"local: {loc}"
    # Só o país, sem cidade (ex.: iFood "Brasil"): costuma ser remoto ou qualquer cidade
    if search.get("accept_country_only", True) and re.fullmatch(r"\s*(brasil|brazil|br|bra)\s*", loc or "", re.I):
        return 8, "Brasil (sem cidade definida)"
    if _any(search.get("premium_locations"), loc) and _any(search.get("premium_companies"), job.get("company", "")):
        return 5, f"{loc} (empresa top)"
    # Híbrido em SP/Campinas: aceito para qualquer empresa (presencial 100% continua só para as prioritárias)
    if search.get("accept_hybrid_premium_locations") and _any(search.get("premium_locations"), loc):
        desc = job.get("description", "") or ""
        hybrid = re.search(r"h[ií]brid|hybrid", f"{loc} {title}", re.I) or (
            re.search(r"h[ií]brid|hybrid", desc, re.I)
            and not re.search(r"100%\s*presencial|fully on.?site|5 (dias|days) (no escrit|in the office|on.?site)|presencial todos os dias",
                              desc, re.I))
        if hybrid and not re.search(r"presencial|on.?site", loc, re.I):
            return 5, f"{loc} (híbrido)"
    return None


def score_job(job: dict, search: dict) -> tuple[int, list[str]] | None:
    """Retorna (score, motivos) ou None se a vaga deve ser descartada."""
    title = job.get("title", "")
    text = f"{title} {job.get('description', '')}"

    age = age_days(job)
    premium = bool(_any(search.get("premium_companies"), job.get("company", "")))
    # Empresas grandes deixam vagas abertas por semanas: prazo maior para elas.
    max_age = search.get("premium_max_age_days", 30) if premium else search.get("max_age_days", 7)
    if age is None or age > max_age:
        return None
    if _any(search.get("exclude_titles"), title):
        return None
    if _any(search.get("exclude_affirmative"), title) or \
            _any(search.get("exclude_affirmative_description"), job.get("description", "")):
        return None
    if not _any(search.get("target_titles"), title):
        return None
    loc = location_check(job, search)
    if loc is None:
        return None
    l_score, l_reason = loc

    # Palavras-chave na descrição: até 50 pontos
    # formato: Nome: [regex, peso]   ou   Nome: peso  (regex = o próprio nome)
    kw = {name: (v if isinstance(v, list) else [re.escape(name), v]) for name, v in (search.get("keywords") or {}).items()}
    total = sum(w for _, w in kw.values()) or 1
    found = [n for n, (pat, _) in kw.items() if re.search(rf"(?<!\w)(?:{pat})(?!\w)", text, re.I)]
    if len(found) < search.get("min_keyword_hits", 1):
        return None
    # 60% do peso total já vale a nota máxima: ninguém pede todas as skills
    k_score = round(50 * min(1.0, sum(kw[n][1] for n in found) / (total * 0.6)))

    r_score = round(10 * max(0.0, 1 - age / max(max_age, 1)))
    score = 30 + k_score + l_score + r_score
    reasons = [f"skills: {', '.join(found)}", l_reason, f"há {age:.0f}d"]
    if premium:
        score += search.get("premium_bonus", 0)
        reasons.append("★ empresa prioritária")
    return min(score, 100), reasons


BR_PLACES = (r"brazil|brasil|\bbra\b|s[aã]o paulo|rio de janeiro|campinas|ribeir[aã]o|curitiba|belo horizonte|"
             r"florian[oó]polis|porto alegre|recife|bras[ií]lia|\bsp\b|\bmg\b|\brj\b|\bpr\b|\bsc\b")
MODES = ("brasil", "exterior", "todas")


def is_brazil_job(job: dict) -> bool:
    """Vaga no Brasil (R$/CLT) x vaga no exterior (USD). Mesma regra usada para a moeda do salário."""
    where = f"{job.get('location', '')} {job.get('title', '')}"
    if re.search(BR_PLACES, where, re.I):
        return True
    if (job.get("lang") or detect_lang(job)) == "pt":
        return True
    return bool(re.search(r"\bCLT\b|R\$", job.get("description", "") or ""))


def search_for(search: dict, mode: str) -> dict:
    """Critérios do modo: no exterior, a seção search.worldwide do profile sobrescreve os padrões."""
    if mode == "exterior":
        return {**search, **(search.get("worldwide") or {})}
    return search


def rank(jobs: list[dict], search: dict, exclude_ids: set[str] = frozenset(), mode: str = "todas") -> list[dict]:
    """mode: 'brasil' (só vagas no Brasil), 'exterior' (só remotas no exterior) ou 'todas'."""
    search = search_for(search, mode)
    ranked, seen = [], set()
    for job in jobs:
        if job["id"] in exclude_ids or not job.get("apply_url"):
            continue
        if mode != "todas" and is_brazil_job(job) != (mode == "brasil"):
            continue
        dedup = (job.get("company", "").lower(), job.get("title", "").lower())
        if dedup in seen:  # mesma vaga anunciada em várias cidades
            continue
        res = score_job(job, search)
        if res is None:
            continue
        seen.add(dedup)
        s, reasons = res
        if s >= search.get("min_score", 50):
            ranked.append({**job, "score": s, "reasons": reasons, "lang": detect_lang(job)})
    ranked.sort(key=lambda j: (j["score"], j.get("posted_at") or ""), reverse=True)
    return ranked
