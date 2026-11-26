"""Teste ponta a ponta com formulários simulados: python tests/test_e2e.py"""
import functools, http.server, os, sys, tempfile, threading
from pathlib import Path
import yaml
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
from playwright.sync_api import sync_playwright
import jobhunter.fill as F
from jobhunter.fill import build_rules, fill_job, run_batches
from jobhunter.tracker import Tracker

handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT / "tests/forms"))
handler.log_message = lambda *a: None
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"

profile = yaml.safe_load((ROOT / "config/profile.example.yaml").read_text(encoding="utf-8"))  # modelo: funciona sem dados pessoais
profile["answers"]["salary_expectation"] = {"brl": 5000, "usd": 1000}
sys.stdout.reconfigure(encoding="utf-8")
F.LEARNED_PATH = Path(tempfile.mkdtemp()) / "respostas.yaml"  # não suja a memória real
profile["resumes"] = {"pt": "tests/curriculo-teste.pdf", "en": "tests/curriculo-teste.pdf"}
profile["ai"] = {"provider": "off"}  # testes não dependem de IA
jobs = [{"id": f"t:{n}", "company": "Acme", "title": "Backend Engineer", "score": 80,
         "apply_url": f"{base}/{n}.html"} for n in ("greenhouse", "lever", "ashby")]
exe = os.environ.get("JH_CHROMIUM_PATH")

# 1) valores preenchidos
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=exe or None)
    for job in jobs:
        page = b.new_page()
        page.add_init_script("window.__noAuto=1")
        page.route("**/*", lambda r: r.continue_())
        missing = fill_job(page, job, profile, build_rules(profile))
        vals = page.evaluate("""() => [...document.querySelectorAll('input,select,textarea')].map(e =>
            `${e.name||e.id}=${e.type==='file' ? (e.files.length ? e.files[0].name : '') : (e.type==='radio'||e.type==='checkbox' ? e.checked : e.value)}`)""")
        print(f"\n--- {job['apply_url'].rsplit('/',1)[1]}\n  " + "\n  ".join(v.replace('\n',' ')[:90] for v in vals))
        print("  PENDENTES:", missing)
        page.screenshot(path=f"data/test-{job['id'][2:]}.png", full_page=True)
    b.close()

# 2) fluxo em lotes + detecção de envio (lever.html se auto-envia em 4s)
Path("data").mkdir(exist_ok=True)
t = Tracker(Path(tempfile.mkdtemp()) / "tracker.csv")
run_batches(jobs, profile, t, batch_size=3, headless=True, auto_close_after=9)
print({k: r["status"] for k, r in t.rows.items()})
assert t.rows["t:lever"]["status"] == "enviada", "detecção de envio falhou"
assert t.rows["t:greenhouse"]["status"] == "pulada"

# 4) formulário em etapas (estilo Gupy): após "Candidatar-se", o robô preenche a etapa nova sozinho
gjob = {"id": "t:gupy", "ats": "gupy", "company": "Acme", "title": "Desenvolvedor Full Stack", "score": 80,
        "location": "São Paulo, SP", "description": "vaga em português com experiência", "apply_url": f"{base}/gupy.html"}
t2 = Tracker(Path(tempfile.mkdtemp()) / "tracker.csv")
run_batches([gjob], profile, t2, batch_size=1, headless=True, auto_close_after=12)
print({k: r["status"] for k, r in t2.rows.items()})
assert t2.rows["t:gupy"]["status"] == "enviada", "etapa nova (Gupy) não foi preenchida ou sobrescreveu o usuário"
print("\nOK")
