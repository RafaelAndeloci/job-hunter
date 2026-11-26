"""Abre cada vaga no navegador, preenche o formulário e PARA antes de enviar.

Regra de segurança: este módulo nunca clica em botões de envio. Ele só digita
em campos, escolhe opções, marca rádios e anexa o currículo. Quem envia é você.

Fluxo de um lote:
  1. abre N abas e preenche cada formulário;
  2. destaca em amarelo os campos obrigatórios que ficaram vazios;
  3. você revisa cada aba, completa o que faltar e clica em Enviar (ou não);
  4. fecha a aba. Quando todas as abas do lote fecham, vem o próximo lote.
O script detecta a tela de confirmação e marca a vaga como "enviada" na planilha.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from playwright.sync_api import BrowserContext, Frame, Page, sync_playwright

# ---------------------------------------------------------------- regras

YES = r"^(yes|sim|y)\b"
NO = r"^(no|não|nao|n)\b"

CONFIRM_RE = re.compile(
    r"thank(s| you) for (applying|your (application|interest))|application (has been |was )?"
    r"(submitted|received|sent)|we('ve| have) received your application|your application is in|"
    r"candidatura (foi )?(enviada|recebida|realizada|conclu[ií]da)|obrigad[oa] por (se candidatar|sua candidatura)|"
    r"você se candidatou|parab[eé]ns.{0,40}candidat",
    re.I,
)

CURRENT_SALARY_RE = (r"(current|last|previous|present|actual|atual|[uú]ltim[oa]|anterior).{0,40}"
                     r"(salary|compensation|pay\b|sal[aá]rio|remunera|ctc)|"
                     r"(salary|sal[aá]rio|remunera\w*).{0,20}(current|atual|anterior|[uú]ltim)")
SALARY_RE = r"salary|compensation|pretens[aã]o|remunera|sal[aá]ri|expected pay|pay expectation|rate expectation"
CONSENT_RE = (r"\bi (declare|have read|agree|accept|consent|acknowledge)|agree to the|consent to|concordo|aceito|"
              r"li e (aceito|concordo)|declaro que|autorizo o (uso|tratamento)|privacy (policy|notice)|"
              r"pol[ií]tica de privacidade|processing of my personal data|armazenados e processados|"
              r"(est[aá]|estou) ciente|voc[eê] (aceita|concorda)|do you (agree|accept|acknowledge)")

SKIP = "__SKIP__"      # deixa o campo para você (não cai em outra regra)
COVER = "__COVER__"
SALARY = "__SALARY__"
CURRENT_SALARY = "__CURRENT_SALARY__"
ACCEPT = "__ACCEPT__"


def build_rules(p: dict) -> list[tuple[str, object]]:
    """(regex do rótulo, valor). A primeira regra que bater vence. Valor pode ser lista (alternativas)."""
    me, a = p["personal"], p["answers"]
    full = f"{me['first_name']} {me['last_name']}"
    rules = [(r["pattern"], r["value"]) for r in p.get("custom_rules", []) or []]
    rules += [
        (CURRENT_SALARY_RE, CURRENT_SALARY),
        (r"first.?name|given.?name|primeiro nome|^nome$|^nome\b(?!.*complet)", me["first_name"]),
        (r"last.?name|family.?name|surname|sobrenome", me["last_name"]),
        (r"preferred.?name|nickname", me["first_name"]),
        (r"full.?name|nome completo|^\W*name\W*$|^name\b|_systemfield_name", full),
        (r"e-?mail", me["email"]),
        (r"phone code|country code|c[oó]digo (do pa[ií]s|de discagem)|\bddi\b", me.get("country", "")),
        (r"phone|telefone|celular|mobile|whatsapp", me["phone"]),
        (r"linkedin", me.get("linkedin", "")),
        (r"github", me.get("github", "")),
        (r"portfolio|portfólio|website|personal site|other.?(website|url|link)", me.get("portfolio") or me.get("github", "")),
        (r"current (company|employer)|empresa atual|^org$|organization|company where you (currently )?work|"
         r"empresa (em )?que (você )?trabalha", me.get("current_company", "")),
        (r"current (title|role|position)|cargo atual", me.get("current_title", "")),
        (SALARY_RE, SALARY),
        (r"notice period|aviso pr[eé]vio", a.get("notice_period", "")),
        (r"start date|when can you start|available to start|disponibilidade para in[ií]cio", a.get("start_date", "")),
        (r"years of ([\w-]+ ){0,3}experience|anos de experi", a.get("years_experience", "")),
        (r"^(?!.*(united states|\bu\.?s\.?a?\b|canada|\buk\b|united kingdom|europe)).*"
         r"(citizen|permanent resident|cidad[aã]o|resid[eê]ncia permanente)", a.get("work_authorization", "")),
        (r"authori[sz]ed|eligible|legally|right to work|autoriza[cç][aã]o de trabalho", a.get("work_authorization", "")),
        (r"sponsor|visa|visto", a.get("sponsorship", "")),
        (r"relocat|mudar de cidade|realoca|on-?site work at|presencial.{0,30}(todos os dias|diariamente)", a.get("willing_to_relocate", "")),
        (r"relatives|parentes|familiares?.{0,40}(trabalh|work)|family members?.{0,40}work", a.get("relatives_at_company", "No")),
        (r"j[aá] (trabalhou|atuou|foi (funcion|colaborad))|(have you|did you) (ever )?(previously )?work(ed)? (at|for|here)|"
         r"worked (here|for us|at \w+) before|ex-?(funcion|colaborad)", a.get("worked_here_before", "No")),
        (r"english|ingl[eê]s", a.get("english_level", "")),
        (r"how did you (hear|find|learn)|where did you (hear|find|see)|como (você )?(soube|conheceu|ficou sabendo)|"
         r"(onde|como) (você )?(descobriu|viu|encontrou)|^source", a.get("how_did_you_hear", "")),
        (r"^(?!.*(hispanic|latino)).*(\brace\b|ra[cç]a|\bcor\b|\bcolou?r\b.{0,10}race)", a.get("race", "")),
        (r"pronoun|pronome", a.get("pronouns", "")),
        (r"sexual orientation|orienta[cç][aã]o sexual", a.get("sexual_orientation", "")),
        (r"^(?!.*(qual|which|tipo|type|cid\b|se (sim|voc[eê])|if (yes|so))).*(disabilit|defici[eê]ncia|\bpcd\b)",
         a.get("disability", "")),
        (r"gender|g[eê]nero", a.get("gender", "")),
        (r"gender|g[eê]nero|race|ra[cç]a|ethnic|etnia|hispanic|latino|veteran|disabilit|defici[eê]ncia|sexual orientation|transgender",
         a.get("eeo_decline", "")),
        (r"\bcity\b|cidade|current location|where are you (based|located)|^location|reside", f"{me.get('city','')}, {me.get('state','')}".strip(", ")),
        (r"country|pa[ií]s", me.get("country", "")),
        (r"cover letter|carta de apresenta|why (do you want|are you interested|.*join)|por que (você )?quer", COVER),
        (CONSENT_RE, ACCEPT),
    ]
    return [(pat, val) for pat, val in rules if val]


def build_trusted_rules(p: dict) -> list[tuple[str, object]]:
    """Dados exatos do candidato (nome, contato, links, cidade): não precisam de IA."""
    me = p["personal"]
    full = f"{me['first_name']} {me['last_name']}"
    rules = [
        (r"^(?!.*(why|por que|porque|motiv|conte|tell|describe|descreva)).*"
         r"(first.?name|given.?name|primeiro nome|^nome\*?$|^nome\b(?!.*complet))", me["first_name"]),
        (r"last.?name|family.?name|surname|sobrenome", me["last_name"]),
        (r"preferred.?name|nickname|nome social", me["first_name"]),
        (r"full.?name|nome completo|^\W*name\W*$|^name\b|_systemfield_name", full),
        (r"^(?!.*(confirm|again|novamente)).*e-?mail", me["email"]),
        (r"phone code|country code|c[oó]digo (do pa[ií]s|de discagem)|\bddi\b", me.get("country", "")),
        (r"^(?!.*(why|por que)).*(phone|telefone|celular|mobile|whatsapp)", me["phone"]),
        (r"\bcpf\b", me.get("cpf", "")),
        (r"linkedin", me.get("linkedin", "")),
        (r"github", me.get("github", "")),
        (r"^(?!.*(company|empresa)).*(portfolio|portf[oó]lio|website|personal site|site pessoal|other.?(website|url|link))",
         me.get("portfolio") or me.get("github", "")),
        (r"^(?!.*(why|por que|which|qual)).*(\bcity\b|cidade|current location|^location|localiza[cç][aã]o \(cidade\))",
         f"{me.get('city','')}, {me.get('state','')}".strip(", ")),
        (r"^\W*(country|pa[ií]s)\W*$", me.get("country", "")),
    ]
    return [(pat, val) for pat, val in rules if val]


RESUME_RE = r"resume|\bcv\b|curr[ií]culo"
COVER_FILE_RE = r"cover"

# ------------------------------------------------------------ salário


def _is_brazil_job(job: dict) -> bool:
    from .score import is_brazil_job
    _lang(job)
    return is_brazil_job(job)


def _num(v) -> float | None:
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"\d[\d.,]*", str(v))
    if not m:
        return None
    n = re.sub(r"[.,]\d{2}$", "", m.group())  # descarta centavos
    return float(re.sub(r"[.,]", "", n))


class SalaryPick:
    """Valor mensal em R$ e USD, para escolher a faixa certa numa lista."""
    def __init__(self, brl, usd):
        self.brl, self.usd = brl, usd


def salary_pick(profile: dict, job: dict, label: str, current: bool = False) -> "SalaryPick | None":
    src = profile["answers"].get("current_salary" if current else "salary_expectation")
    if not isinstance(src, dict):
        return None
    brl, usd = (_num(src.get("brl")) or None), (_num(src.get("usd")) or None)  # 0 = não informado
    if brl is None and usd is None:
        return None
    # se a vaga é no Brasil e as faixas não dizem a moeda, vale o R$; fora, USD
    if not _is_brazil_job(job) and usd is not None:
        brl = brl if re.search(r"R\$|BRL|reais|CLT", label, re.I) else None
    return SalaryPick(brl, usd)


def salary_answer(profile: dict, job: dict, label: str, field_type: str, current: bool = False) -> str | None:
    """Expectativa (ou salário atual) em R$ CLT para vagas no Brasil e USD para as demais."""
    a = profile["answers"]
    src = a.get("current_salary") if current else a.get("salary_expectation")
    if isinstance(src, dict):
        if re.search(r"R\$|\bBRL\b|reais|\bCLT\b", label, re.I):
            cur = "brl"
        elif re.search(r"\bUSD\b|US\$|dollar|d[oó]lar", label, re.I):
            cur = "usd"
        else:
            cur = "brl" if _is_brazil_job(job) else "usd"
        monthly = _num(src.get(cur)) or None  # 0 = não informado
        if monthly is None:
            return None
    else:  # formato antigo: texto livre
        return str(src) if src else None

    annual = bool(re.search(r"annual|per year|yearly|/ ?year|\banual|por ano|ao ano", label, re.I))
    value = monthly * (12 if annual else 1)
    if field_type == "number" or re.search(r"only (the )?numer|numeric value|numbers? only|digits only|apenas (o )?(valor )?n[uú]m|"
                                           r"somente (o )?(valor )?n[uú]m|sem (s[ií]mbolo|moeda|r\$)|no currency", label, re.I):
        return str(int(value))  # campo numérico: um valor só (o topo da faixa, para a pretensão)
    mult = 12 if annual else 1
    lo, hi = _num(src.get(f"{cur}_min")), _num(src.get(f"{cur}_max"))
    kind = src.get(f"{cur}_type") or ("CLT" if cur == "brl" else "")   # ex.: salário atual "PJ"

    def money(v):
        return f"R$ {v:,.0f}".replace(",", ".") if cur == "brl" else f"USD {v:,.0f}"

    if not current and lo and hi:  # pretensão em faixa: "R$ 8.500 a R$ 10.000"
        txt = f"{money(lo * mult)} a {money(hi * mult)}" if cur == "brl" else f"{money(lo * mult)} - {money(hi * mult)}"
    else:
        txt = money(value)
    if cur == "brl":
        return txt + (f" por ano ({kind})" if annual else f" ({kind}, mensal)")
    return txt + ("/year" if annual else "/month") + (f" ({kind})" if kind else "")


# ------------------------------------------------- memória de respostas

LEARNED_PATH = Path("config/respostas_aprendidas.yaml")
# perguntas que nunca devem ir para a memória (códigos de uso único, captchas, senhas)
JUNK_Q_RE = re.compile(r"verifica|verification|c[oó]digo de seguran|security code|captcha|\botp\b|token|senha|password|"
                       r"enter the \d+-character|digite o c[oó]digo", re.I)
# dados pessoais sensíveis: ficam só na memória local, nunca vão para a IA
SENSITIVE_Q_RE = re.compile(r"\bcpf\b|\brg\b|documento|passaporte|passport|\bcnh\b|\bpis\b|ssn|social security|"
                            r"data de nascimento|birth|endere[cç]o|address|\bcep\b|zip", re.I)


def norm_q(q: str) -> str:
    q = re.sub(r"[*✱]|\((optional|opcional)\)", " ", (q or "").lower())
    q = re.sub(r"\s+", " ", q).strip(" :?.-–")
    return q[:220]


def load_learned() -> dict:
    import yaml
    try:
        return yaml.safe_load(LEARNED_PATH.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return {}


def save_learned(learned: dict):
    import yaml
    LEARNED_PATH.parent.mkdir(parents=True, exist_ok=True)
    header = ("# Respostas que o robô aprendeu com os formulários que você enviou.\n"
              "# Chave = pergunta (normalizada), valor = sua resposta. Pode editar ou apagar à vontade.\n\n")
    LEARNED_PATH.write_text(header + yaml.safe_dump(dict(sorted(learned.items())), allow_unicode=True, width=200),
                            encoding="utf-8")


def learn_from_snapshot(snapshot: list[dict], rules, learned: dict, job: dict) -> int:
    """Guarda as respostas que você deu e que as regras não sabiam (ou que você corrigiu)."""
    company = (job.get("company") or "").lower()
    answers: dict[str, object] = {}
    for f in snapshot or []:
        q = norm_q(f.get("label", ""))
        if not q or f.get("type") in ("file", "password"):
            continue
        if f["type"] in ("radio", "checkbox"):
            if f.get("checked") and f.get("option"):
                prev = answers.get(q)
                if f["type"] == "checkbox" and prev:
                    answers[q] = (prev if isinstance(prev, list) else [prev]) + [f["option"]]
                else:
                    answers[q] = f["option"]
            continue
        val = (f.get("selText") if f["tag"] == "select" else f.get("value")) or ""
        val = val.strip()
        if val and not re.match(r"^(select|choose|selecione|please|--)", val, re.I):
            answers[q] = val
    new = 0
    for q, val in answers.items():
        if re.search(f"{SALARY_RE}|{CURRENT_SALARY_RE}", q, re.I):
            continue  # salário depende da moeda da vaga: fica nas regras
        sval = " ".join(val) if isinstance(val, list) else val
        if JUNK_Q_RE.search(q) or _fold(q) == _fold(sval):
            continue  # códigos de verificação, captchas, opções confundidas com pergunta
        if len(sval) > 400 or (company and company in sval.lower()):
            continue  # texto longo ou específico desta empresa
        rule = _match(rules, q)
        if rule == ACCEPT:
            continue  # termos/consentimento: regra própria, não precisa memorizar
        if rule is not None and rule not in (SKIP,) and not isinstance(rule, list) and str(rule) == sval:
            continue  # as regras já respondem isso
        if learned.get(q) != val:
            learned[q] = val
            new += 1
    return new


# ------------------------------------------------- coleta de campos (JS)

COLLECT_JS = r"""
() => {
  const txt = el => (el ? (el.innerText || el.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const visible = el => {
    if (el.type === 'file') return true;
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const ownLabel = el => {
    let t = '';
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = txt(l); }
    if (!t && el.getAttribute('aria-labelledby'))
      t = el.getAttribute('aria-labelledby').split(/\s+/).map(i => txt(document.getElementById(i))).join(' ');
    if (!t && el.closest('label')) t = txt(el.closest('label'));
    if (!t) t = el.getAttribute('aria-label') || '';
    return t;
  };
  const questionOf = el => {
    const fs = el.closest('fieldset');
    if (fs && fs.querySelector('legend')) return txt(fs.querySelector('legend'));
    let c = el.parentElement;
    const key = el.name || el.id;
    for (let i = 0; c && i < 6; i++, c = c.parentElement) {
      // não sobe além do bloco da própria pergunta
      if ([...c.querySelectorAll('input, select, textarea')].some(o => (o.name || o.id) !== key && o.type !== 'hidden')) break;
      const l = c.querySelector(':scope > label, :scope > legend, :scope > .application-label, :scope > div > label, [class*="label" i]');
      if (l && !l.contains(el)) return txt(l);
    }
    return '';
  };
  // texto ao redor do campo (descrição/ajuda da pergunta), para a IA entender o contexto
  const helpOf = (el, label) => {
    const c = el.closest('fieldset, .field, .application-question, [class*="question" i], [class*="field" i], li')
              || (el.parentElement && el.parentElement.parentElement) || el.parentElement;
    let t = txt(c);
    if (label && t.startsWith(label)) t = t.slice(label.length);
    return t.trim().slice(0, 400);
  };
  const out = [];
  let i = 0;
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type) || el.disabled || !visible(el)) continue;
    // inputs auxiliares escondidos de componentes (React-Select etc.)
    if (type !== 'file' && el.getAttribute('aria-hidden') === 'true' && el.tabIndex < 0) continue;
    el.setAttribute('data-jh', String(i));
    const isChoice = type === 'radio' || type === 'checkbox';
    const isSel = el.tagName === 'SELECT';
    const placeholderSel = isSel && el.selectedIndex === 0 && /^(select|choose|selecione|please|--|\s*$)/i.test((el.options[0] || {}).text || '');
    out.push({
      idx: i++, tag: el.tagName.toLowerCase(), type,
      label: isChoice ? (questionOf(el) || ownLabel(el)) : (ownLabel(el) || questionOf(el)),
      option: isChoice ? ownLabel(el) : '',
      name: el.name || el.id || '', placeholder: el.placeholder || '',
      role: el.getAttribute('role') || '',
      required: el.required || el.getAttribute('aria-required') === 'true' || /\*|✱/.test(ownLabel(el) || questionOf(el)),
      value: isChoice ? '' : isSel ? (el.selectedIndex >= 0 && !placeholderSel ? el.value : '') : (el.value || ''),
      selText: isSel && el.selectedIndex >= 0 && !placeholderSel ? el.options[el.selectedIndex].text.trim() : '',
      checked: !!el.checked,
      seen: el.hasAttribute('data-jh-seen'),
      help: helpOf(el, isChoice ? (questionOf(el) || ownLabel(el)) : (ownLabel(el) || questionOf(el))),
      maxlength: el.maxLength > 0 ? el.maxLength : null,
      readonly: !!el.readOnly && el.tagName === 'INPUT' && !isChoice,
      options: isSel ? [...el.options].map(o => o.text.trim()) : [],
    });
  }
  return out;
}
"""

HIGHLIGHT_JS = """
(idxs) => idxs.forEach(i => {
  const el = document.querySelector(`[data-jh="${i}"]`);
  if (el) { el.style.outline = '3px solid #f5b800'; el.style.background = '#fff8d6'; }
})
"""

BANNER_JS = """
([title, msg]) => {
  if (document.getElementById('jh-banner')) document.getElementById('jh-banner').remove();
  const b = document.createElement('div');
  b.id = 'jh-banner';
  b.style.cssText = 'position:fixed;bottom:16px;right:16px;z-index:2147483647;max-width:380px;'
    + 'background:#111;color:#fff;font:13px/1.4 system-ui,sans-serif;padding:12px 14px;'
    + 'border-radius:10px;box-shadow:0 6px 24px rgba(0,0,0,.35);white-space:pre-wrap';
  b.innerHTML = '<b></b><div></div><small style="opacity:.7;cursor:pointer">[fechar aviso]</small>';
  b.querySelector('b').textContent = title;
  b.querySelector('div').textContent = msg;
  b.querySelector('small').onclick = () => b.remove();
  document.body.appendChild(b);
}
"""

# Quando você clica em Enviar: tira uma foto das respostas (para a memória) e avisa o Python.
# Não interfere no clique.
WATCH_SUBMIT_JS = """
(() => {
  const SUBMIT = /submit|send application|apply|enviar|candidatar|finalizar|concluir/i;
  const STEP = /continuar|pr[oó]xim|next|avan[cç]ar|salvar|save/i;   // etapas de formulários longos (Gupy...)
  const notify = (final) => {
    let snap = [];
    try { snap = (__COLLECT__)(); } catch (e) {}
    try { window.__jhSubmitted && window.__jhSubmitted(snap, final); } catch (e) {}
  };
  document.addEventListener('submit', () => notify(true), true);
  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('button, input[type=submit], [role=button]');
    if (!b) return;
    const t = b.innerText || b.value || '';
    if (SUBMIT.test(t)) notify(true);
    else if (STEP.test(t)) notify(false);
  }, true);
})();
""".replace("__COLLECT__", COLLECT_JS.strip())

# ----------------------------------------------------------- preenchimento


def _match(rules, *texts):
    for t in texts:
        t = (t or "").strip()
        if not t:
            continue
        for pat, val in rules:
            if re.search(pat, t, re.I):
                return val
    return None


def _fold(s: str) -> str:
    """minúsculas e sem acentos: 'São José' == 'sao jose'."""
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def _pick_option(options: list[str], answer) -> str | None:
    if isinstance(answer, list):  # alternativas, na ordem de preferência
        for alt in answer:
            got = _pick_option(options, alt)
            if got:
                return got
        return None
    a = _fold(str(answer))
    alts = {a}
    if re.match(YES, a, re.I):
        alts |= {"yes", "sim"}
    if re.match(NO, a, re.I):
        alts |= {"no", "não", "nao"}
    if "brazil" in a or "brasil" in a:
        alts |= {"brazil", "brasil"}
    if "decline" in a:
        alts |= {"decline", "prefer not", "i don't wish", "não desejo", "prefiro não", "não quero responder",
                 "prefiro não responder", "prefiro não informar", "prefiro não declarar", "não informar", "não declarar"}
    if a == ACCEPT.lower():
        alts = {"i have read", "i accept", "i agree", "accept", "agree", "concordo", "aceito", "li e", "yes", "sim"}
    clean = [(o, _fold(o)) for o in options if o.strip() and not re.match(r"^(select|choose|selecione|please|--)", o.strip(), re.I)]
    alts = {_fold(x) for x in alts}
    # masculino/feminino equivalentes (branco/branca, pardo/parda, preto/preta, amarelo/amarela)
    for x in list(alts):
        m = re.fullmatch(r"(branc|pard|pret|amarel|negr)[oa]s?", x)
        if m:
            alts |= {m.group(1) + "o", m.group(1) + "a"}
    alts.discard("")

    def word_in(x, text):
        return re.search(rf"(?<![a-z0-9]){re.escape(x)}(?![a-z0-9])", text) is not None

    for o, ol in clean:  # 1) exato
        if ol in alts:
            return o
    for o, ol in clean:  # 2) a opção começa com a resposta (palavra inteira): "Branco: Pessoas com..."
        if any(word_in(x, ol[:len(x) + 1]) and ol.startswith(x) for x in alts):
            return o
    for o, ol in clean:  # 3) a resposta aparece como palavra inteira na opção (nunca "branca" dentro de "brancas")
        if any(len(x) > 2 and word_in(x, ol) for x in alts):
            return o
    return None


def _lang(job):
    if "lang" not in job:
        from .score import detect_lang
        job["lang"] = detect_lang(job)
    return job["lang"]


_PT_WORDS = re.compile(
    r"\b(voc[eê]|qual|quais|seu|sua|seus|suas|nome|sobrenome|telefone|celular|cidade|estado|pa[ií]s|empresa|"
    r"cargo|curr[ií]culo|anexar|anexe|enviar|candidat\w*|pretens[aã]o|sal[aá]rio|experi[eê]ncia|disponibilidade|"
    r"possui|j[aá]|onde|como|por que|g[eê]nero|ra[cç]a|defici[eê]ncia|n[ií]vel|forma[cç][aã]o|endere[cç]o|"
    r"data|nascimento|conte|descreva|informe|selecione|vaga|trabalh\w*|[uú]ltim[oa]|atual|ensino|grau)\b", re.I)
_EN_WORDS = re.compile(
    r"\b(you|your|what|which|name|first|last|phone|city|country|company|resume|attach|upload|submit|salary|"
    r"experience|years|how|why|where|are|do|have|please|select|current|location|website|gender|race|"
    r"disability|work|position|role|job)\b", re.I)


def form_lang(fields: list[dict]) -> str:
    """'pt' se ALGUMA pergunta do formulário estiver em português; senão 'en'."""
    for f in fields:
        text = " ".join(filter(None, [f.get("label"), f.get("placeholder")]))
        pt = len(_PT_WORDS.findall(text)) + (2 if re.search(r"[çãõ]", text, re.I) else 0)
        if pt and pt > len(_EN_WORDS.findall(text)):
            return "pt"
    return "en"


def resume_for(profile: dict, job: dict) -> Path:
    """Currículo em PT para vaga em português, EN para o resto."""
    resumes = profile.get("resumes") or {}
    path = resumes.get(_lang(job)) or resumes.get("en") or profile.get("resume_path", "")
    return Path(path).resolve()


def cover_for(profile: dict, job: dict) -> str:
    cl = profile.get("cover_letter", "")
    if isinstance(cl, dict):
        cl = cl.get(_lang(job)) or cl.get("en", "")
    return cl.format(company=job["company"], title=job["title"])


def _pick_salary_range(options: list[str], pick: "SalaryPick") -> str | None:
    """Escolhe a faixa ("R$ 8.000 a R$ 10.000", "Acima de R$ 15 mil"...) que contém o valor."""
    def nums(t):
        out = []
        for m in re.finditer(r"(\d[\d.,]*)\s*(mil|k)?", t, re.I):
            v = _num(m.group(1))
            if v is not None:
                out.append(v * (1000 if m.group(2) else 1))
        return out
    for o in options:
        ns = nums(o)
        if not ns or re.match(r"^(select|choose|selecione|please|--)", o.strip(), re.I):
            continue
        usd = bool(re.search(r"USD|US\$|\$\s*\d(?!.*R\$)", o)) and "R$" not in o
        monthly = pick.usd if usd else pick.brl
        if monthly is None:
            continue
        value = monthly * 12 if max(ns) > 60000 and monthly < 60000 else monthly  # faixas anuais
        if len(ns) >= 2:
            lo, hi = min(ns[:2]), max(ns[:2])
        elif re.search(r"at[eé]|up to|below|less than|menos de|abaixo", o, re.I):
            lo, hi = 0, ns[0]
        elif re.search(r"acima|above|more than|mais de|over|\+", o, re.I):
            lo, hi = ns[0], float("inf")
        else:
            lo = hi = ns[0]
        if lo <= value <= hi:
            return o
    return None


def _choose(options: list[str], ans) -> str | None:
    if isinstance(ans, SalaryPick):
        return _pick_salary_range(options, ans)
    got = _pick_option(options, ans)
    if got is None and isinstance(ans, str) and "," in ans:  # "São José, SC" -> "São José"
        got = _pick_option(options, ans.split(",")[0])
    return got


# Listas totalmente customizadas (ex.: input readonly do BTG): descobre as opções pelo que APARECEU
# na tela depois do clique, sem depender de role/aria.
_VISIBLE = ("e.checkVisibility ? e.checkVisibility({opacityProperty: true, visibilityProperty: true}) "
            ": (e.getBoundingClientRect().width > 0)")
_PRE_JS = "() => document.querySelectorAll('body *').forEach(e => { if (" + _VISIBLE + ") e.setAttribute('data-jh-pre', '1'); })"
_NEW_OPTS_JS = """() => { const out = []; let i = 0;
  document.querySelectorAll('[data-jh-opt]').forEach(e => e.removeAttribute('data-jh-opt'));
  for (const e of document.querySelectorAll('body *')) {
    if (e.hasAttribute('data-jh-pre') || e.closest('#jh-banner') || !(__VISIBLE__)) continue;
    const t = (e.innerText || '').replace(/\\s+/g, ' ').trim();
    if (!t || t.length > 160) continue;
    // só folhas: ignora contêineres (a lista inteira) que têm filhos com texto
    if ([...e.querySelectorAll('*')].some(c => (c.innerText || '').trim())) continue;
    e.setAttribute('data-jh-opt', String(i++)); out.push(t);
  }
  return out; }""".replace("__VISIBLE__", _VISIBLE)
_CLEAN_JS = "() => document.querySelectorAll('[data-jh-pre]').forEach(e => e.removeAttribute('data-jh-pre'))"
# Plano B: opções dentro do bloco do próprio campo (o menor ancestral que só contém este input)
_LOCAL_OPTS_JS = """(el) => { const out = []; let i = 0;
  document.querySelectorAll('[data-jh-opt]').forEach(e => e.removeAttribute('data-jh-opt'));
  let box = el.parentElement;
  for (let k = 0; box && k < 5; k++, box = box.parentElement) {
    if (box.querySelectorAll('input, select, textarea').length > 1) return out;
    if (box.querySelector('ul, ol, [role=listbox], [class*=option i], [class*=item i]')) break;
  }
  if (!box) return out;
  const skip = [(el.placeholder || ''), (el.value || '')].map(s => s.trim()).filter(Boolean);
  for (const e of box.querySelectorAll('li, [role=option], [class*=option i], span, div')) {
    if (!(__VISIBLE__) || e.querySelector('input')) continue;
    const t = (e.innerText || '').replace(/\\s+/g, ' ').trim();
    if (!t || t.length > 160 || skip.includes(t) || /\\*$/.test(t)) continue;
    if ([...e.querySelectorAll('*')].some(c => (c.innerText || '').trim())) continue;
    e.setAttribute('data-jh-opt', String(i++)); out.push(t);
  }
  return out; }""".replace("__VISIBLE__", _VISIBLE)


def _custom_options(frame: Frame, loc) -> list[str]:
    """Clica num campo-lista customizado e devolve os textos das opções que surgiram (lista fica aberta)."""
    frame.evaluate(_PRE_JS)

    def click_normal():
        loc.click(timeout=2000)

    def click_event():  # rótulo flutuante por cima do campo: dispara o clique direto no input
        loc.dispatch_event("click")

    def click_icon():   # seta/ícone ao lado do campo
        loc.locator("xpath=following-sibling::*[1]").click(timeout=2000)

    try:
        loc.scroll_into_view_if_needed(timeout=3000)
        for opener in (click_normal, click_event, click_icon):
            try:
                opener()
            except Exception:
                continue
            frame.wait_for_timeout(600)
            found = [t for t in frame.evaluate(_NEW_OPTS_JS) if t]
            if not found:  # a página já deixava a lista "visível": procura dentro do bloco do campo
                found = [t for t in loc.evaluate(_LOCAL_OPTS_JS) if t]
            if found:
                return found
        return []
    finally:
        frame.evaluate(_CLEAN_JS)


def _close_list(frame: Frame, loc):
    try:
        loc.press("Escape")
    except Exception:
        pass
    frame.wait_for_timeout(150)


def _custom_select(frame: Frame, loc, ans) -> bool:
    found = _custom_options(frame, loc)
    choice = _choose(found, ans) if found else None
    if choice is None:
        _close_list(frame, loc)
        return False
    frame.locator(f'[data-jh-opt="{found.index(choice)}"]').first.click(timeout=4000)
    frame.wait_for_timeout(250)
    return True


def _open_list(frame: Frame, loc):
    """Abre uma lista "bonita". Clique às vezes falha (input minúsculo, iframe, sobreposição):
    nesse caso usa o teclado (foco + seta para baixo), que o React-Select também aceita."""
    try:
        loc.scroll_into_view_if_needed(timeout=3000)
        loc.click(timeout=2500)
    except Exception:
        loc.focus(timeout=3000)
        loc.press("ArrowDown")
    frame.wait_for_timeout(500)
    if not frame.locator('[role="option"]:visible').count():
        try:
            loc.press("ArrowDown")
            frame.wait_for_timeout(400)
        except Exception:
            pass


def _combobox(frame: Frame, loc, ans) -> bool:
    """Abre a lista (React-Select etc.), escolhe a melhor opção e clica nela."""
    opts = frame.locator('[role="option"]:visible')  # ignora listas escondidas (ex.: DDI do telefone)

    def texts():
        try:
            return [t.strip() for t in opts.all_inner_texts()]
        except Exception:
            return []

    _open_list(frame, loc)
    found = texts()
    choice = _choose(found, ans) if found and len(found) <= 80 else None
    if choice is None and isinstance(ans, str):
        # lista longa ou carregada sob demanda: digita para filtrar
        query = ans.split(",")[0].strip()
        if re.fullmatch(r"brazil|brasil", query, re.I):
            query = "Bra"
        loc.fill("")
        loc.press_sequentially(query[:30], delay=35)  # teclas reais: buscas assíncronas precisam
        for _ in range(10):
            frame.wait_for_timeout(400)
            found = texts()
            choice = _choose(found, ans)
            if choice:
                break
    if choice is None:
        try:
            loc.fill("")
            loc.press("Escape")
        except Exception:
            pass
        return False
    opts.nth(found.index(choice)).click(timeout=5000)
    frame.wait_for_timeout(250)
    return True


def _lever_location(frame: Frame, loc, city: str) -> bool:
    """Lever exige escolher a cidade na lista de sugestões (senão o envio falha)."""
    loc.fill("")
    loc.press_sequentially(city, delay=40)
    opt = frame.locator(".dropdown-location").first
    try:
        opt.wait_for(state="visible", timeout=6000)
        opt.click(timeout=3000)
    except Exception:
        return False
    for _ in range(15):  # o Lever grava a escolha com um pequeno atraso
        frame.wait_for_timeout(200)
        if frame.evaluate("() => (document.querySelector('input[name=selectedLocation]') || {}).value"):
            return True
    return False


MARK_SEEN_JS = "() => document.querySelectorAll('[data-jh]').forEach(e => e.setAttribute('data-jh-seen', '1'))"

# Conta campos visíveis que o robô ainda não processou (etapa nova de um formulário em várias telas)
UNSEEN_JS = r"""
() => [...document.querySelectorAll('input, textarea, select')].filter(el => {
  const t = (el.type || '').toLowerCase();
  if (['hidden','submit','button','image','reset','search','file'].includes(t) || el.disabled) return false;
  if (el.hasAttribute('data-jh-seen') || el.getAttribute('aria-hidden') === 'true') return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
}).length
"""


def fill_frame(frame: Frame, rules, job: dict, profile: dict, only_new: bool = False) -> list[str]:
    """Preenche um frame e devolve os rótulos dos obrigatórios que ficaram vazios.
    only_new=True: só mexe em campos que ainda não tinha visto (nunca sobrescreve o que você digitou)."""
    fields = frame.evaluate(COLLECT_JS)
    if not fields:
        return []
    try:
        return _fill_fields(frame, fields, rules, job, profile, only_new)
    finally:
        try:
            frame.evaluate(MARK_SEEN_JS)
        except Exception:
            pass


def _combobox_options(frame: Frame, idx: int, limit: int = 120) -> list[str] | None:
    """Abre uma lista "bonita" só para ler as opções (para a IA escolher). None = lista grande/de busca."""
    loc = frame.locator(f'[data-jh="{idx}"]')
    try:
        _open_list(frame, loc)
        opts = [t.strip() for t in frame.locator('[role="option"]:visible').all_inner_texts()]
        loc.press("Escape")
        frame.wait_for_timeout(150)
        return opts if 0 < len(opts) <= limit else None
    except Exception:
        return None


def _ask_ai(frame: Frame, fields: list[dict], job: dict, profile: dict, learned: dict, trusted, rules, only_new: bool):
    """Monta as perguntas que a memória e os dados exatos não resolvem e pede à IA, numa chamada só.
    Retorna {idx: resposta} ou None se a IA falhar (aí valem as regras antigas)."""
    ai = profile["_ai"]
    items, groups = [], set()
    for f in fields:
        if only_new and f.get("seen"):
            continue
        if f["type"] == "file" or not (f["label"] or f["name"] or f["placeholder"]):
            continue
        q = norm_q(f["label"])
        if (q and q in learned) or _match(trusted, f["label"], f["name"], f["placeholder"]) is not None:
            continue
        if _match(rules, f["label"], f["name"], f["placeholder"]) in (SALARY, CURRENT_SALARY):
            continue  # salário é calculado pelo código
        item = {"id": str(f["idx"]), "question": f["label"] or f["placeholder"] or f["name"],
                "help": f.get("help", ""), "required": f["required"],
                # idioma da resposta = idioma da pergunta (calculado aqui: modelos pequenos erram isso)
                "answer_language": "português" if form_lang([f]) == "pt" else "inglês"}
        if f["type"] in ("radio", "checkbox"):
            group = f["name"] or f["label"]
            if group in groups:
                continue
            groups.add(group)
            opts = [g for g in fields if (g["name"] or g["label"]) == group]
            if any(g["checked"] for g in opts):
                continue
            if f["type"] == "checkbox" and len(opts) == 1:
                item.update(type="checkbox único (marcar = concordar/sim)", options=[f["option"] or "Sim"],
                            question=f["label"] or f["option"])
            else:
                item.update(type=f["type"] + (" (várias escolhas)" if f["type"] == "checkbox" else ""),
                            options=[g["option"] for g in opts])
        elif f["value"]:
            continue
        elif f["tag"] == "select":
            item.update(type="select", options=[o for o in f["options"]
                                                if o and not re.match(r"^(select|choose|selecione|please|--)", o, re.I)])
        elif f["role"] == "combobox":
            opts = _combobox_options(frame, f["idx"])
            item.update(type="combobox" if opts else "texto (campo de busca)", options=opts or [])
        elif f.get("readonly"):
            loc = frame.locator(f'[data-jh="{f["idx"]}"]')
            try:
                opts = _custom_options(frame, loc)
                _close_list(frame, loc)
            except Exception:
                opts = []
            if not opts:
                continue
            item.update(type="lista (escolha uma opção)", options=opts[:150])
        else:
            item.update(type="textarea" if f["tag"] == "textarea" else f"texto ({f['type']})",
                        max_chars=f.get("maxlength"))
        items.append(item)
    if not items:
        return {}
    try:
        out = ai.answer(job, items)
        for it in items:  # guarda as opções para validar a resposta da IA
            if it["id"] in out and it.get("options"):
                out[it["id"]]["options"] = it["options"]
        return out
    except Exception as e:
        print(f"     IA indisponível ({type(e).__name__}: {str(e)[:120]}) — usando regras")
        return None


def _fill_fields(frame: Frame, fields: list[dict], rules, job: dict, profile: dict, only_new: bool) -> list[str]:
    learned = profile.get("_learned") or {}
    # idioma do currículo/carta = idioma do FORMULÁRIO: qualquer pergunta em português -> PT, senão EN
    job = {**job, "lang": form_lang(fields)}
    cover = cover_for(profile, job)
    resume = resume_for(profile, job)
    missing, highlight, done_groups = [], [], set()

    def pending(f, why=""):
        missing.append((f["label"] or f["option"] or f["name"] or f["placeholder"]) + why)
        highlight.append(f["idx"])

    trusted = profile.get("_trusted") or build_trusted_rules(profile)
    ai = profile.get("_ai")
    ai_answers = _ask_ai(frame, fields, job, profile, learned, trusted, rules, only_new) if ai and ai.enabled else None

    def answer(f, *texts):
        """Memória > dados exatos > IA > regras antigas (só se a IA estiver desligada/falhar)."""
        q = norm_q(f["label"])
        ans = _match(trusted, *texts)          # dados exatos do profile.yaml (nome, contato, links, cidade)
        if ans is None and q:
            ans = learned.get(q)               # memória: o que você já respondeu antes
        if ans is None and _match(rules, *texts) in (SALARY, CURRENT_SALARY):
            ans = _match(rules, *texts)  # salário: cálculo exato (moeda, faixa, anual), não IA
        if ans is None and ai_answers is not None:
            a = ai_answers.get(str(f["idx"])) or {}
            got = a.get("answer") or None
            opts = a.get("options")
            if got and opts and not (isinstance(got, list) or _choose(opts, got)):
                got = None  # a IA respondeu algo que não está na lista: tenta a regra antiga abaixo
            elif got or str(f["idx"]) in ai_answers:
                return got  # vazio = a IA não quis inventar: fica para você
        if ans is None:
            ans = _match(rules, *texts)
        is_options = f["tag"] == "select" or f["role"] == "combobox"
        if ans in (SALARY, CURRENT_SALARY) and is_options:
            # lista de faixas salariais: escolhe a faixa que contém o seu valor
            ans = salary_pick(profile, job, f["label"], current=ans == CURRENT_SALARY)
        elif ans == SALARY:
            ans = salary_answer(profile, job, f["label"], f["type"])
        elif ans == CURRENT_SALARY:
            ans = salary_answer(profile, job, f["label"], f["type"], current=True)
        elif ans == COVER:
            ans = cover if f["tag"] == "textarea" else None
        elif ans == SKIP:
            ans = None
        if ans == ACCEPT and not f["required"]:
            ans = None  # só aceita termos obrigatórios (marketing etc. fica com você)
        return ans

    for f in fields:
        if only_new and f.get("seen"):
            continue
        loc = frame.locator(f'[data-jh="{f["idx"]}"]')
        label, name = f["label"], f["name"]
        try:
            if f["type"] in ("radio", "checkbox"):
                group = name or label
                if group not in done_groups and any(g["checked"] for g in fields if (g["name"] or g["label"]) == group):
                    done_groups.add(group)  # já tem opção marcada (por você ou pelo site): não mexe
                    continue
            if f["type"] == "file":
                if only_new and resume.exists() and frame.evaluate(
                        "i => { const e = document.querySelector(`[data-jh=\"${i}\"]`); return !!(e && e.files && e.files.length) }", f["idx"]):
                    continue
                if re.search(RESUME_RE, f"{label} {name}", re.I) and not re.search(COVER_FILE_RE, f"{label} {name}", re.I):
                    if resume.exists():
                        loc.set_input_files(str(resume))
                        continue
                if f["required"]:
                    pending(f)
                continue

            if f["type"] in ("radio", "checkbox"):
                group = name or label
                if group in done_groups:
                    continue
                opts = [g for g in fields if (g["name"] or g["label"]) == group]
                ans = answer(f, label, f["option"])
                if ans is not None and len(opts) == 1 and f["type"] == "checkbox":
                    # checkbox único (ex.: "Concordo com os termos")
                    if ans == ACCEPT or re.match(YES, str(ans), re.I) or ans == f["option"]:
                        loc.check(timeout=3000)
                        done_groups.add(group)
                        continue
                elif ans is not None:
                    wanted = ans if isinstance(ans, list) else [ans]
                    hit = False
                    for w in wanted:
                        choice = _pick_option([g["option"] for g in opts], w)
                        if choice is not None:
                            target = next(g for g in opts if g["option"] == choice)
                            frame.locator(f'[data-jh="{target["idx"]}"]').check(timeout=3000)
                            hit = True
                            if f["type"] == "radio":
                                break
                    if hit:
                        done_groups.add(group)
                        continue
                if f["required"] and not any(g["checked"] for g in opts):
                    pending(f)
                done_groups.add(group)
                continue

            if f["value"]:  # já preenchido (ex.: pelo próprio site)
                continue
            if not (label or name or f["placeholder"]):
                continue  # campo auxiliar invisível (ex.: input de validação do React-Select)
            ans = answer(f, label, name, f["placeholder"])
            if ans is None or ans == "" or ans == ACCEPT and f["tag"] != "select" and f["role"] != "combobox":
                if f["required"]:
                    pending(f)
                continue

            if f["tag"] == "select":
                choice = _choose(f["options"], ans)
                if choice:
                    loc.select_option(label=choice, timeout=3000)
                elif f["required"]:
                    pending(f)
            elif name == "location" and "lever.co" in frame.url:
                if not _lever_location(frame, loc, profile["personal"].get("city", str(ans))):
                    pending(f, " (escolha a cidade na lista)")
            elif f["role"] == "combobox":  # listas "bonitas" (React-Select, busca de cidade...)
                if not _combobox(frame, loc, ans):
                    if f["required"]:
                        pending(f)
            elif f.get("readonly"):  # lista customizada (input somente-leitura que abre opções)
                if not _custom_select(frame, loc, ans if not isinstance(ans, list) else ans[0]):
                    if f["required"]:
                        pending(f)
            elif isinstance(ans, (list, SalaryPick)):
                if f["required"]:
                    pending(f)
            else:
                loc.fill(str(ans), timeout=3000)
                me = profile["personal"]
                if str(ans) in (me.get("phone"), me.get("cpf")) and ans:
                    # campo com máscara ("(11) 91234-5678", "000.000.000-00"): se os dígitos não bateram,
                    # digita só os números (telefone sem o +55)
                    want = re.sub(r"\D", "", str(ans))
                    if re.sub(r"\D", "", loc.input_value()) != want:
                        if str(ans) == me.get("phone"):
                            want = re.sub(r"\D", "", re.sub(r"^\+?55\s*", "", str(ans)))
                        loc.fill(want)
        except Exception as e:  # campo exótico: deixa para você
            pending(f, f" (erro: {type(e).__name__})")

    if highlight:
        frame.evaluate(HIGHLIGHT_JS, highlight)
    return missing


def open_application(page: Page):
    """Garante que o formulário esteja visível (algumas páginas têm botão 'Apply')."""
    page.wait_for_load_state("domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    has_form = any(fr.locator("input[type=email], input[type=file]").count() for fr in page.frames)
    if not has_form:
        btn = page.get_by_role("link", name=re.compile(r"^\s*(apply|candidat)", re.I)).or_(
            page.get_by_role("button", name=re.compile(r"^\s*(apply|candidat)", re.I))).first
        if btn.count():
            btn.click(timeout=5000)
            page.wait_for_timeout(2500)


GUPY_MSG = ("Vaga Gupy: clique em \"Candidatar-se\" (faça login na 1ª vez; o navegador lembra).\n"
            "A cada etapa eu preencho o que souber em ~3 s. Confira, complete os amarelos e clique em "
            "Continuar/Finalizar — esses botões são seus. Depois feche a aba.")

FIELDS_LOG = Path("data/campos_novos.jsonl")


def refill_page(page: Page, job: dict, profile: dict, rules) -> list[str] | None:
    """Se apareceu uma etapa nova do formulário (campos não vistos), preenche só esses campos.
    Retorna as pendências novas, ou None se não havia nada novo."""
    frames = []
    for fr in page.frames:
        try:
            if fr.evaluate(UNSEEN_JS) > 0:
                frames.append(fr)
        except Exception:
            pass
    if not frames:
        return None
    page.wait_for_timeout(700)  # deixa a etapa terminar de renderizar
    missing = []
    for fr in frames:
        try:
            if "gupy.io" in fr.url:  # registra os campos da Gupy para melhorar as regras depois
                import json as _json
                FIELDS_LOG.parent.mkdir(exist_ok=True)
                with FIELDS_LOG.open("a", encoding="utf-8") as fh:
                    for f in fr.evaluate(COLLECT_JS):
                        if not f.get("seen"):
                            fh.write(_json.dumps({"url": fr.url[:120], "label": f["label"][:200], "type": f["type"],
                                                  "tag": f["tag"], "role": f["role"], "options": f["options"][:15]},
                                                 ensure_ascii=False) + "\n")
            missing += fill_frame(fr, rules, job, profile, only_new=True)
        except Exception as e:
            missing.append(f"(etapa ignorada: {type(e).__name__})")
    title = f"{job['company']} — {job['title']}"
    msg = ("Etapa preenchida. Confira e clique em Continuar/Enviar." if not missing else
           "Etapa nova — complete os campos em amarelo:\n• " + "\n• ".join(missing[:12]))
    try:
        page.evaluate(BANNER_JS, [title, msg])
    except Exception:
        pass
    return missing


def fill_job(page: Page, job: dict, profile: dict, rules) -> list[str]:
    page.goto(job["apply_url"], timeout=45000)
    title = f"{job['company']} — {job['title']}  (score {job.get('score','?')})"
    if job.get("ats") == "gupy":
        # Gupy exige login: você clica em "Candidatar-se"; depois o robô acompanha a aba e
        # preenche cada etapa nova (refill_page). Os botões Continuar/Finalizar são seus.
        page.wait_for_load_state("domcontentloaded")
        try:
            page.evaluate(MARK_SEEN_JS)
            page.evaluate(BANNER_JS, [title, GUPY_MSG])
        except Exception:
            pass
        return ["Gupy: clique em Candidatar-se; o robô preenche cada etapa"]
    open_application(page)
    missing = []
    for fr in page.frames:
        try:
            missing += fill_frame(fr, rules, job, profile)
        except Exception as e:
            missing.append(f"(frame ignorado: {type(e).__name__})")
    n_inputs = 0
    for fr in page.frames:
        try:
            n_inputs += fr.locator("input:not([type=hidden]), textarea, select").count()
        except Exception:
            pass
    if n_inputs == 0:  # site que o robô não sabe preencher: não finge que terminou
        missing.append("formulário não encontrado — clique em Apply/Candidatar e preencha manualmente")
    msg = ("Tudo preenchido. Revise e clique em Enviar." if not missing else
           "Complete os campos em amarelo:\n• " + "\n• ".join(missing[:12]))
    msg += "\nDepois feche esta aba."
    try:
        page.evaluate(BANNER_JS, [title, msg])
    except Exception:
        pass
    return missing


def _confirmed(page: Page) -> bool:
    for fr in page.frames:
        try:
            if CONFIRM_RE.search(fr.locator("body").inner_text(timeout=500)):
                return True
        except Exception:
            pass
    return False


PANEL_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>job-hunter — painel</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 16px;background:#f6f7f9;color:#111}
h1{font-size:22px}#st{background:#fff;border-radius:10px;padding:16px 20px;box-shadow:0 2px 10px rgba(0,0,0,.08);white-space:pre-wrap}
.tip{color:#555;font-size:14px}</style></head><body>
<h1>job-hunter — painel de controle</h1>
<div id="st">Iniciando...</div>
<p class="tip">Para cada aba de vaga: revise, complete os campos em amarelo, clique em <b>Enviar</b> se aprovar
e <b>feche a aba</b>. Não quer a vaga? Só feche a aba. Quando todas as abas do lote forem fechadas, o próximo lote abre sozinho.<br>
Para parar: feche esta janela do navegador ou aperte Ctrl+C no terminal (o progresso é salvo).</p>
</body></html>"""


def run_batches(jobs: list[dict], profile: dict, tracker, batch_size: int = 10, headless: bool = False,
                auto_close_after: float | None = None):
    """Preenche as vagas em lotes. auto_close_after (seg) existe só para testes."""
    rules = build_rules(profile)
    learned = load_learned()
    from .ai import FormAI
    ai = FormAI(profile, learned)
    profile = {**profile, "_learned": learned, "_ai": ai, "_trusted": build_trusted_rules(profile)}
    print(f"Memória: {len(learned)} resposta(s) aprendida(s) em {LEARNED_PATH}")
    print(f"IA: {ai.describe()}" + ("  (respostas registradas em data/ia_respostas.jsonl)" if ai.enabled else ""))
    user_dir = Path("data/browser-profile").resolve()
    exe = os.environ.get("JH_CHROMIUM_PATH")
    n_batches = (len(jobs) + batch_size - 1) // batch_size
    with sync_playwright() as pw:
        ctx: BrowserContext = pw.chromium.launch_persistent_context(
            str(user_dir), headless=headless, executable_path=exe or None,
            viewport=None if not headless else {"width": 1280, "height": 900}, args=["--start-maximized"])
        state: dict[str, dict] = {}
        closed = {"browser": False}
        ctx.on("close", lambda _: closed.update(browser=True))

        def on_submit(source, snapshot=None, final=True):
            for st in state.values():
                if st["page"] == source["page"]:
                    if final:
                        st["clicked"] = True
                    if snapshot:  # foto das respostas de cada etapa/frame, para a memória
                        st.setdefault("snaps", []).append(snapshot)

        ctx.expose_binding("__jhSubmitted", on_submit)
        ctx.add_init_script(WATCH_SUBMIT_JS)
        panel = {"page": ctx.pages[0] if ctx.pages else ctx.new_page()}

        def show(text: str):
            """Atualiza a aba-painel (recria se você a fechou)."""
            try:
                if panel["page"].is_closed():
                    panel["page"] = ctx.new_page()
                if not panel["page"].evaluate("() => !!document.getElementById('st')"):
                    panel["page"].set_content(PANEL_HTML)
                panel["page"].evaluate("t => document.getElementById('st').textContent = t", text)
            except Exception:
                pass

        def tick(ms: int):
            """Espera processando eventos do navegador, em qualquer aba ainda aberta."""
            for pg in [panel["page"], *[st["page"] for st in state.values()]]:
                if not pg.is_closed():
                    try:
                        pg.wait_for_timeout(ms)
                        return
                    except Exception:
                        continue
            time.sleep(ms / 1000)

        def finalize(interrupted: bool):
            for jid, st in state.items():
                if st.get("done"):
                    continue
                if st["confirmed"]:
                    status = "enviada"
                elif st["clicked"]:
                    status = "enviada?"
                elif interrupted and not st["page"].is_closed():
                    continue  # aba ainda aberta: fica "preenchida" e volta na próxima rodada
                else:
                    status = "pulada"
                tracker.set_status(jid, status)
                st["done"] = True
                print(f"  {status:9} {st['job']['company']} — {st['job']['title']}")
            tracker.save()
            # Memória: aprende com o que você preencheu nas etapas em que clicou em Continuar/Enviar
            new = 0
            for st in state.values():
                if st.get("snaps") and not st.get("learned"):
                    for snap in st["snaps"]:
                        new += learn_from_snapshot(snap, rules, learned, st["job"])
                    st["learned"] = True
            if new:
                save_learned(learned)
                print(f"  memória: {new} resposta(s) nova(s) guardada(s) em {LEARNED_PATH}")

        try:
            for b, start in enumerate(range(0, len(jobs), batch_size), 1):
                if closed["browser"]:
                    break
                batch = jobs[start:start + batch_size]
                print(f"\n=== Lote {b}/{n_batches}: {len(batch)} vagas ===")
                state.clear()
                for k, job in enumerate(batch, 1):
                    show(f"Lote {b}/{n_batches}: abrindo e preenchendo vaga {k}/{len(batch)}...\n{job['company']} — {job['title']}")
                    page = ctx.new_page()
                    try:
                        missing = fill_job(page, job, profile, rules)
                        tracker.mark_filled(job, missing)
                        flag = "OK " if not missing else f"{len(missing)} pendente(s)"
                        print(f"  [{flag}] {job['company']} — {job['title']}")
                    except Exception as e:
                        print(f"  [ERRO] {job['company']} — {job['title']}: {type(e).__name__}: {str(e)[:120]}")
                        tracker.mark_filled(job, [f"erro ao abrir: {type(e).__name__}"])
                    state[job["id"]] = {"page": page, "clicked": False, "confirmed": False, "job": job}
                tracker.save()

                print("  -> AGORA É COM VOCÊ: revise cada aba, clique em Enviar nas que aprovar e FECHE a aba.\n"
                      "     O próximo lote abre quando todas as abas deste lote estiverem fechadas.")
                waited, last_open = 0.0, None
                while not closed["browser"]:
                    open_sts = [st for st in state.values() if not st["page"].is_closed()]
                    if not open_sts:
                        break
                    if len(open_sts) != last_open:
                        last_open = len(open_sts)
                        names = "\n".join(f"  • {st['job']['company']} — {st['job']['title']}" for st in open_sts)
                        print(f"     aguardando você: {last_open} aba(s) aberta(s)")
                        show(f"Lote {b}/{n_batches} — aguardando você: {last_open} aba(s) aberta(s)\n\n{names}")
                    for st in open_sts:
                        if not st["confirmed"] and _confirmed(st["page"]):
                            st["confirmed"] = True
                            print(f"     confirmação de envio detectada: {st['job']['company']} — {st['job']['title']}")
                        elif not st["confirmed"] and waited % 3 < 1.5:  # ~a cada 3 s: etapa nova?
                            try:
                                new_missing = refill_page(st["page"], st["job"], profile, rules)
                            except Exception:
                                new_missing = None
                            if new_missing is not None:
                                print(f"     etapa nova preenchida ({len(new_missing)} pendente(s)): "
                                      f"{st['job']['company']} — {st['job']['title']}")
                    tick(1500)
                    waited += 1.5
                    if auto_close_after is not None and waited >= auto_close_after:
                        for st in state.values():
                            if not st["page"].is_closed():
                                if _confirmed(st["page"]):
                                    st["confirmed"] = True
                                st["page"].close()
                finalize(interrupted=closed["browser"])
            show("Fim! Todas as vagas da lista foram processadas. Pode fechar o navegador.")
        except KeyboardInterrupt:
            print("\nInterrompido (Ctrl+C). Salvando o que já foi feito...")
            finalize(interrupted=True)
        finally:
            try:
                ctx.close()
            except Exception:
                pass
