"""Ouvre la page de Moby comme le fait pywebview sur Mac (WebKit, même sécurité de page) et vérifie qu'elle démarre.

    python installer/test/page_webkit.py <dossier écrit par « Moby --selftest --page-dir=… »> [webkit|chromium]

On rejoue le vrai script d'amorçage de pywebview (api.js puis finish.js, plateforme « cocoa ») et on répond aux appels
avec ce que le moteur a renvoyé au selftest. Échec si le menu ne s'affiche pas ou si une page plante."""
import json
import os
import sys
import importlib.util

from playwright.sync_api import sync_playwright

src = sys.argv[1]
engine = sys.argv[2] if len(sys.argv) > 2 else "webkit"
read = lambda n: open(os.path.join(src, n), encoding="utf-8").read()
js_dir = os.path.join(os.path.dirname(importlib.util.find_spec("webview").origin), "js")   # sans importer pywebview
api_js = open(os.path.join(js_dir, "api.js"), encoding="utf-8").read() % {"token": "test", "platform": "cocoa"}
funcs = json.dumps([{"func": n, "params": []} for n in json.loads(read("api.json"))])
finish_js = open(os.path.join(js_dir, "finish.js"), encoding="utf-8").read() % {"functions": funcs.replace("\\", "\\\\").replace("'", "\\'")}
answers = {"boot": json.loads(read("boot.json")), "state": json.loads(read("state.json")),
           "upscale_probe": {"w": 1920, "h": 1080, "dur": 12.0}}
bridge = """
window.__answers = %s;
window.__calls = [];
window.webkit = {messageHandlers: {jsBridge: {postMessage(s) {
  const m = JSON.parse(s); window.__calls.push(m.funcName);
  const v = m.funcName in window.__answers ? window.__answers[m.funcName] : null;
  // comme pywebview (window.evaluate_js) : la réponse revient par un eval(), soumis à la sécurité de la page sur WebKit.
  // Si la page interdit eval, la réponse n'arrive jamais : c'était la fenêtre blanche sur Mac.
  const json = JSON.stringify(JSON.stringify(v === undefined ? null : v));
  if (!window.__viaEval) { setTimeout(() => { const cb = (window.pywebview._returnValuesCallbacks[m.funcName] || {})[m.id];
                                                if (cb) cb({value: JSON.parse(json)}); }, 5); return; }
  setTimeout(() => { try { eval('window.pywebview._returnValuesCallbacks["' + m.funcName + '"]["' + m.id + '"]({value: ' + json + '})'); }
                     catch (e) { window.__evalBlocked = String(e); } }, 5);
}}}};
""" % json.dumps(answers)

# les scripts de pywebview sont ajoutés en fin de page, comme scripts de la page : la sécurité de la page (CSP)
# s'applique donc à eux comme dans la vraie fenêtre WebKit (sinon le navigateur de test l'ignorerait)
html = read("page.html")
# WebKit (Mac) : les réponses passent par eval comme dans la vraie fenêtre ; ailleurs (WebView2 ne bloque pas cet eval),
# on les remet directement
bridge = bridge.replace("window.__answers =", "window.__viaEval = %s;\nwindow.__answers =" % ("true" if engine == "webkit" or "'unsafe-eval'" in html else "false"))
tail = "".join(f"<script>{c}</script>" for c in (bridge + api_js, "setTimeout(() => {" + finish_js + "}, 300);"))
page_file = os.path.abspath(os.path.join(src, "page_test.html"))
with open(page_file, "w", encoding="utf-8") as f:
    f.write(html.replace("</body>", tail + "</body>") if "</body>" in html else html + tail)
errors = []
with sync_playwright() as p:
    kw = {"args": ["--no-sandbox"]} if engine == "chromium" else {}
    if os.environ.get("PW_EXE"):
        kw["executable_path"] = os.environ["PW_EXE"]
    b = getattr(p, engine).launch(**kw)
    pg = b.new_page(viewport={"width": 1360, "height": 860})
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto("file://" + page_file)
    pg.wait_for_timeout(2500)
    navs = pg.eval_on_selector_all("#side .nav", "n => n.map(x => x.dataset.page || x.textContent.trim())")
    print("menu :", navs)
    if pg.evaluate("() => window.__evalBlocked || ''"):
        print("eval bloqué :", pg.evaluate("() => window.__evalBlocked"))
    if len(navs) < 4:
        pg.screenshot(path=os.path.join(src, "echec.png"))
        sys.exit("ÉCHEC : la page reste vide (le menu ne s'affiche pas)")
    for i in range(len(navs)):
        pg.evaluate("(i) => document.querySelectorAll('#side .nav')[i].click()", i)
        pg.wait_for_timeout(250)
    pg.evaluate("() => { const n = [...document.querySelectorAll('#side .nav')].find(x => (x.dataset.page || '').includes('video')); if (n) n.click(); }")
    pg.wait_for_timeout(300)
    pg.screenshot(path=os.path.join(src, "page.png"))
    b.close()
real = [e for e in errors if not any(k in e for k in ("unsafe-eval", "EvalError", "Refused to evaluate", "eval"))]
print("erreurs ignorées (pywebview / eval) :", len(errors) - len(real))
if real:
    sys.exit("ÉCHEC : erreurs dans la page :\n" + "\n".join(real[:10]))
print("OK : la page démarre et toutes les rubriques s'ouvrent")
