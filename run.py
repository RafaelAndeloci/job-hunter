#!/usr/bin/env python3
"""job-hunter — candidaturas em sites de carreiras com aprovação humana.

Comandos:
  python run.py init              cria o SEU config/profile.yaml (primeira vez)
  python run.py doctor            confere instalação e configuração
  python run.py discover         busca vagas novas nas empresas de config/companies.yaml
  python run.py rank [--top 50]   pontua e mostra as melhores vagas para o seu perfil
  python run.py fill [--batch 10] abre e preenche os formulários (você revisa e envia)
  python run.py daily             discover + rank + fill, respeitando o limite diário

  rank, fill e daily aceitam o modo:
    (padrão)      só vagas no Brasil (remotas no Brasil e nas cidades do seu profile.yaml)
    --worldwide   só vagas remotas no exterior (LATAM, global, Américas) — salário em USD
    --all         as duas juntas

  python run.py status           resumo da planilha data/tracker.csv
  python run.py pendentes         lista as vagas preenchidas sem status final (numeradas)
  python run.py mark enviada 1 3  marca os números da lista de pendentes (enviada | pulada)
  python run.py add <url>         adiciona empresa pela URL do site de carreiras
  python run.py check [--prune]   valida (e limpa) os slugs de companies.yaml
  python run.py pacote            gera um .zip para compartilhar o projeto, sem dados pessoais
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

from jobhunter.discover import fetch_all, parse_career_url, FETCHERS
from jobhunter.score import rank
from jobhunter.tracker import Tracker

ROOT = Path(__file__).parent
CFG, DATA = ROOT / "config", ROOT / "data"
JOBS_FILE = DATA / "jobs.json"
MODE_LABEL = {"brasil": "no Brasil", "exterior": "remotas no exterior", "todas": "Brasil + exterior"}
MODE_FLAG = {"brasil": "", "exterior": " --worldwide", "todas": " --all"}


def mode_of(args) -> str:
    if getattr(args, "worldwide", False):
        return "exterior"
    if getattr(args, "all", False):
        return "todas"
    return "brasil"


def shortlist_file(mode: str) -> Path:
    return DATA / f"shortlist_{mode}.json"


def load_yaml(name):
    path = CFG / name
    if not path.exists():
        sys.exit(f"Arquivo {path} não encontrado. "
                 + ("Copie config/profile.example.yaml para config/profile.yaml e preencha." if name == "profile.yaml" else ""))
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def cmd_discover(_):
    companies = load_yaml("companies.yaml")
    print(f"Buscando vagas em {sum(len(v or []) for v in companies.values())} empresas...")
    jobs, errors = fetch_all(companies)
    DATA.mkdir(exist_ok=True)
    JOBS_FILE.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
    print(f"{len(jobs)} vagas coletadas -> {JOBS_FILE}")
    for e in errors:
        print("  aviso:", e)


def build_shortlist(top: int, mode: str = "brasil"):
    profile = load_yaml("profile.yaml")
    if not JOBS_FILE.exists():
        sys.exit("Rode primeiro: python run.py discover")
    jobs = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
    tracker = Tracker(DATA / "tracker.csv")
    ranked = rank(jobs, profile["search"], exclude_ids=tracker.handled_ids(), mode=mode)
    shortlist = ranked[:top]
    shortlist_file(mode).write_text(json.dumps(shortlist, ensure_ascii=False, indent=1), encoding="utf-8")
    return profile, tracker, ranked, shortlist


def cmd_rank(args):
    mode = mode_of(args)
    _, _, ranked, shortlist = build_shortlist(args.top, mode)
    print(f"[modo: vagas {MODE_LABEL[mode]}] {len(ranked)} vagas compatíveis; top {len(shortlist)}:\n")
    for i, j in enumerate(shortlist, 1):
        print(f"{i:3}. [{j['score']:3}] {j['company']} — {j['title']}  ({'; '.join(j['reasons'])})")
    print(f"\nLista salva em {shortlist_file(mode)}. Remova dela o que não quiser antes do 'fill{MODE_FLAG[mode]}'.")


def cmd_fill(args):
    from jobhunter.fill import run_batches  # importa Playwright só quando precisa
    profile = load_yaml("profile.yaml")
    for path in (profile.get("resumes") or {"": profile.get("resume_path", "")}).values():
        if not Path(path).exists():
            print(f"Atenção: currículo não encontrado em {path} — o anexo ficará pendente.")
    mode = mode_of(args)
    sl = shortlist_file(mode)
    if not sl.exists():
        sys.exit(f"Rode primeiro: python run.py rank{MODE_FLAG[mode]}")
    tracker = Tracker(DATA / "tracker.csv")
    limit = profile["search"].get("daily_limit", 50)
    remaining = limit - tracker.filled_today()
    if remaining <= 0:
        sys.exit(f"Limite diário de {limit} formulários atingido. Volte amanhã!")
    done = tracker.handled_ids()
    jobs = [j for j in json.loads(sl.read_text(encoding="utf-8")) if j["id"] not in done][:remaining]
    if not jobs:
        sys.exit(f"Nada para preencher (modo: vagas {MODE_LABEL[mode]}).")
    print(f"[modo: vagas {MODE_LABEL[mode]}] Preenchendo {len(jobs)} formulários "
          f"(restam {remaining} hoje), em lotes de {args.batch}.")
    run_batches(jobs, profile, tracker, batch_size=args.batch, headless=args.headless,
                auto_close_after=args.auto_close)
    cmd_status(None)


def cmd_daily(args):
    cmd_discover(args)
    profile = load_yaml("profile.yaml")
    mode = mode_of(args)
    _, _, ranked, _ = build_shortlist(profile["search"].get("daily_limit", 50), mode)
    print(f"[modo: vagas {MODE_LABEL[mode]}] {len(ranked)} vagas compatíveis ainda não tratadas.")
    cmd_fill(args)


def cmd_status(_):
    t = Tracker(DATA / "tracker.csv")
    c = Counter(r["status"] for r in t.rows.values())
    print(f"\nPlanilha: {t.path}")
    print(f"  hoje: {t.filled_today()} preenchidas | total: " + ", ".join(f"{k}={v}" for k, v in c.items()))


def _pending(t: Tracker) -> list[dict]:
    rows = [r for r in t.rows.values() if r["status"] in ("preenchida", "enviada?")]
    return sorted(rows, key=lambda r: r["filled_at"])


def cmd_pendentes(_):
    rows = _pending(Tracker(DATA / "tracker.csv"))
    if not rows:
        print("Nenhuma vaga pendente.")
        return
    for i, r in enumerate(rows, 1):
        print(f"{i:3}. [{r['status']:10}] {r['company']} — {r['title']}\n       {r['url']}")
    print("\nMarque com, por exemplo:  python run.py mark enviada 1 4 7   |   python run.py mark pulada 2 3")
    print("Vagas que ficarem 'preenchida' voltam na próxima rodada do fill.")


def cmd_mark(args):
    t = Tracker(DATA / "tracker.csv")
    rows = _pending(t)
    nums = list(range(1, len(rows) + 1)) if args.numeros == ["todas"] else [int(n) for n in args.numeros]
    for n in nums:
        if not 1 <= n <= len(rows):
            sys.exit(f"Número {n} fora da lista (1–{len(rows)}). Rode 'python run.py pendentes'.")
    for n in nums:
        r = rows[n - 1]
        t.set_status(r["job_id"], args.status)
        print(f"  {args.status:8} {r['company']} — {r['title']}")
    t.save()


def cmd_add(args):
    parsed = parse_career_url(args.url)
    if not parsed:
        sys.exit("URL não reconhecida. Suportado: Greenhouse, Lever, Ashby, SmartRecruiters e Gupy.")
    ats, slug = parsed
    companies = load_yaml("companies.yaml")
    companies.setdefault(ats, [])
    if slug in companies[ats]:
        print(f"{ats}/{slug} já está na lista.")
        return
    companies[ats].append(slug)
    (CFG / "companies.yaml").write_text(yaml.safe_dump(companies, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"Adicionado: {ats}/{slug}")


def cmd_check(args):
    import urllib.error
    import re
    companies = load_yaml("companies.yaml")
    dead = []
    for ats, slugs in companies.items():
        if ats not in FETCHERS:
            continue
        for slug in list(slugs or []):
            try:
                n = len(FETCHERS[ats](slug))
                print(f"  ok    {ats}/{slug}: {n} vagas")
            except urllib.error.HTTPError as e:
                print(f"  FALHA {ats}/{slug}: HTTP {e.code}" + (" -> removida" if args.prune and e.code == 404 else ""))
                if args.prune and e.code == 404:
                    dead.append((ats, slug))
            except Exception as e:
                print(f"  FALHA {ats}/{slug}: {e}")
    if dead:
        # remove só as linhas mortas, preservando comentários e a ordem do arquivo
        path = CFG / "companies.yaml"
        out, section = [], None
        for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
            m = re.match(r"^(\w[\w-]*):", line)
            if m:
                section = m.group(1)
            item = re.match(r"^\s*-\s*([^\s#]+)", line)
            if item and (section, item.group(1)) in dead:
                continue
            out.append(line)
        path.write_text("".join(out), encoding="utf-8")
        print(f"{len(dead)} empresa(s) inexistente(s) removida(s) de companies.yaml")


# ----------------------------------------------------------------- primeiros passos

def _ask(prompt: str, default: str = "") -> str:
    try:
        got = input(f"  {prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    except EOFError:
        got = ""
    return got or default


def cmd_init(args):
    """Cria o config/profile.yaml desta pessoa a partir do modelo (o arquivo fica só no computador dela)."""
    import re
    import shutil
    dest = CFG / "profile.yaml"
    if dest.exists() and not args.force:
        sys.exit(f"{dest} já existe. Edite-o direto, ou rode 'python run.py init --force' para recomeçar do zero.")
    text = (CFG / "profile.example.yaml").read_text(encoding="utf-8")
    text = re.sub(r"\A(#.*\n)+", "# Seu perfil — tudo que o robô digita vem daqui. Este arquivo NÃO é compartilhado.\n", text)
    interactive = sys.stdin.isatty() and not args.yes
    if interactive:
        print("Vamos criar o seu perfil (Enter para pular; dá para editar tudo depois em config/profile.yaml).\n")
        fields = [("first_name", "Primeiro nome"), ("last_name", "Sobrenome completo"), ("email", "E-mail"),
                  ("phone", "Telefone com DDI (ex.: +55 11 91234-5678)"), ("city", "Cidade"), ("state", "Estado (UF)"),
                  ("linkedin", "URL do LinkedIn"), ("github", "URL do GitHub"),
                  ("current_company", "Empresa atual (ou última)"), ("current_title", "Cargo atual (ou último)")]
        for key, label in fields:
            value = _ask(label)
            if value:
                text = re.sub(rf'^(  {key}: )".*?"', lambda m: f'{m.group(1)}"{value}"', text, count=1, flags=re.M)
        for lang, label in (("pt", "Caminho do currículo em PORTUGUÊS (PDF)"), ("en", "Caminho do currículo em INGLÊS (PDF)")):
            src = _ask(label).strip('"')
            if src and Path(src).is_file():
                shutil.copy(src, CFG / f"curriculo_{lang}.pdf")
                print(f"    copiado para config/curriculo_{lang}.pdf")
            elif src:
                print(f"    não encontrei {src} — copie depois para config/curriculo_{lang}.pdf")
    dest.write_text(text, encoding="utf-8")
    print(f"\nCriado {dest}.")
    print("Próximos passos:\n"
          "  1. Abra config/profile.yaml e revise: salário, keywords (suas skills), target_titles, locations e ai.extra_context.\n"
          "  2. Coloque seus currículos em config/curriculo_pt.pdf e config/curriculo_en.pdf (se ainda não copiou).\n"
          "  3. Rode 'python run.py doctor' para conferir a instalação.\n"
          "  4. Rode 'python run.py daily' para a primeira rodada.")


def cmd_doctor(_):
    """Confere instalação e configuração, com a correção sugerida para cada problema."""
    import shutil
    import urllib.request
    ok_all = True

    def show(ok, msg, fix=""):
        nonlocal ok_all
        ok_all &= bool(ok)
        print(f"  {'OK ' if ok else 'XX '} {msg}" + ("" if ok or not fix else f"\n        -> {fix}"))

    show(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}", "instale o Python 3.10 ou mais novo")
    prof_path = CFG / "profile.yaml"
    profile = None
    if not prof_path.exists():
        show(False, "config/profile.yaml", "rode: python run.py init")
    else:
        try:
            profile = yaml.safe_load(prof_path.read_text(encoding="utf-8"))
            me = profile.get("personal", {})
            filled = me.get("email") not in ("", "voce@exemplo.com") and me.get("first_name") not in ("", "Seu")
            show(filled, "config/profile.yaml com seus dados", "edite personal: (nome, e-mail, telefone...) no config/profile.yaml")
            for lang, path in (profile.get("resumes") or {}).items():
                show(Path(path).exists(), f"currículo {lang}: {path}", f"copie seu PDF para {path}")
            sal = (profile.get("answers") or {}).get("salary_expectation") or {}
            show(bool(sal.get("brl") or sal.get("usd")), "pretensão salarial definida",
                 "preencha answers.salary_expectation (senão os campos de salário ficam para você)")
        except Exception as e:
            show(False, f"config/profile.yaml inválido: {e}", "confira a indentação (YAML usa espaços, não tab)")
    try:
        companies = load_yaml("companies.yaml")
        show(True, f"config/companies.yaml: {sum(len(v or []) for v in companies.values())} empresas")
    except SystemExit:
        show(False, "config/companies.yaml", "o arquivo faz parte do projeto; baixe de novo")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            pw.chromium.launch().close()
        show(True, "Playwright + Chromium")
    except Exception as e:
        show(False, f"Playwright/Chromium ({type(e).__name__})",
             "rode: pip install -r requirements.txt  e  python -m playwright install chromium")
    ai = (profile or {}).get("ai") or {}
    provider = ai.get("provider", "off")
    if provider == "ollama":
        url = ai.get("ollama_url", "http://localhost:11434").rstrip("/")
        try:
            tags = json.load(urllib.request.urlopen(f"{url}/api/tags", timeout=5))
            names = [m["name"] for m in tags.get("models", [])]
            show(True, f"Ollama rodando em {url}")
            model = ai.get("model", "")
            show(model in names or f"{model}:latest" in names, f"modelo {model} instalado", f"rode: ollama pull {model}")
        except Exception:
            show(False, f"Ollama em {url}", "instale em https://ollama.com e abra o Ollama (ou use ai.provider: off)")
    elif provider == "claude":
        import os
        show(bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")),
             "chave da API da Anthropic", "defina a variável de ambiente ANTHROPIC_API_KEY")
        try:
            import anthropic  # noqa: F401
            show(True, "pacote anthropic")
        except ImportError:
            show(False, "pacote anthropic", "rode: pip install anthropic")
    else:
        show(True, "IA desligada (ai.provider: off) — só regras e memória")
    free_gb = shutil.disk_usage(ROOT).free / 1e9
    show(free_gb > 2, f"espaço livre no disco: {free_gb:.1f} GB", "libere espaço (o navegador e os logs precisam de alguns GB)")
    print("\nTudo certo! Rode: python run.py daily" if ok_all else "\nCorrija os itens marcados com XX e rode o doctor de novo.")


def _ignored(rel: str, patterns: list[str]) -> bool:
    import fnmatch
    parts = rel.split("/")
    for pat in patterns:
        if pat.endswith("/"):
            name = pat.rstrip("/")
            if "/" in name:
                if rel.startswith(name + "/"):
                    return True
            elif name in parts[:-1]:
                return True
        elif fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(parts[-1], pat):
            return True
    return False


def cmd_pacote(args):
    """Gera um .zip para compartilhar só com o código e os modelos — nada pessoal."""
    import zipfile
    patterns = [l.strip() for l in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.startswith("#")]
    files = []
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT).as_posix()
        if p.is_file() and not _ignored(rel, patterns) and not rel.endswith(".zip"):
            files.append((p, rel))
    # trava de segurança: procura os SEUS dados (do seu profile.yaml) nos arquivos que iriam no zip
    markers = []
    prof = CFG / "profile.yaml"
    if prof.exists():
        me = (yaml.safe_load(prof.read_text(encoding="utf-8")) or {}).get("personal", {})
        for key in ("email", "phone", "cpf", "last_name", "linkedin", "github"):
            v = str(me.get(key) or "").strip()
            if len(v) >= 6 and v not in ("voce@exemplo.com", "+55 11 91234-5678", "Sobrenome Completo"):
                markers.append(v)
    leaks = []
    for p, rel in files:
        try:
            content = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        leaks += [f"{rel}: contém '{m}'" for m in markers if m in content]
    if leaks:
        print("NÃO gerei o pacote: encontrei dados seus em arquivos que seriam compartilhados:")
        print("\n".join("  - " + x for x in leaks))
        sys.exit(1)
    out = Path(args.saida) if args.saida else ROOT.parent / "job-hunter-compartilhar.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p, rel in files:
            z.write(p, f"job-hunter/{rel}")
    print(f"Pacote criado: {out}  ({len(files)} arquivos, sem dados pessoais)")
    for _, rel in files:
        print("   ", rel)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("discover").set_defaults(fn=cmd_discover)
    def add_mode(p):
        g = p.add_mutually_exclusive_group()
        g.add_argument("--worldwide", action="store_true", help="só vagas remotas no exterior (salário em USD)")
        g.add_argument("--all", action="store_true", help="vagas no Brasil e no exterior")

    p = sub.add_parser("rank"); p.add_argument("--top", type=int, default=50); add_mode(p); p.set_defaults(fn=cmd_rank)
    for name, fn in (("fill", cmd_fill), ("daily", cmd_daily)):
        p = sub.add_parser(name)
        add_mode(p)
        p.add_argument("--batch", type=int, default=10, help="abas abertas por vez")
        p.add_argument("--headless", action="store_true", help=argparse.SUPPRESS)
        p.add_argument("--auto-close", type=float, default=None, help=argparse.SUPPRESS)
        p.set_defaults(fn=fn)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("pendentes").set_defaults(fn=cmd_pendentes)
    p = sub.add_parser("mark"); p.add_argument("status", choices=["enviada", "pulada"])
    p.add_argument("numeros", nargs="+", help="números da lista de pendentes, ou 'todas'"); p.set_defaults(fn=cmd_mark)
    p = sub.add_parser("add"); p.add_argument("url"); p.set_defaults(fn=cmd_add)
    p = sub.add_parser("check"); p.add_argument("--prune", action="store_true", help="remove slugs que não existem")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("init", help="cria o seu config/profile.yaml a partir do modelo")
    p.add_argument("--force", action="store_true", help="recria mesmo se já existir")
    p.add_argument("--yes", action="store_true", help="não faz perguntas (só copia o modelo)")
    p.set_defaults(fn=cmd_init)
    sub.add_parser("doctor", help="confere instalação e configuração").set_defaults(fn=cmd_doctor)
    p = sub.add_parser("pacote", help="gera um .zip para compartilhar, sem dados pessoais")
    p.add_argument("--saida", help="caminho do .zip (padrão: ../job-hunter-compartilhar.zip)")
    p.set_defaults(fn=cmd_pacote)
    for stream in (sys.stdout, sys.stderr):  # console do Windows: evita erro com acentos/símbolos
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
