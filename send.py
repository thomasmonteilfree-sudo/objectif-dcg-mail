"""Mail du matin d'Objectif DCG.
Lit les inscriptions (mailsubs/<code>) et les programmes (plans/<code>) dans Firebase,
puis envoie à chacun son programme du jour via Brevo. Lancé par GitHub Actions."""
import os, json, html, datetime, zoneinfo, sys
import requests
from google.oauth2 import service_account
from google.auth.transport.requests import Request

DB = os.environ.get("DB_URL", "https://objectif-dcg-default-rtdb.europe-west1.firebasedatabase.app").rstrip("/")
SITE = os.environ.get("SITE_URL", "https://objectif-dcg.netlify.app")
SENDER = {"email": os.environ["SENDER_EMAIL"], "name": os.environ.get("SENDER_NAME", "Objectif DCG")}
BREVO = os.environ["BREVO_KEY"]
FORCE = os.environ.get("FORCE", "") == "true"
MAX = 280          # plafond Brevo gratuit : 300 mails par jour
STALE = 60         # jours sans visite avant de supprimer l'inscription

now = datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Paris"))
today = now.strftime("%Y-%m-%d")

creds = service_account.Credentials.from_service_account_info(
    json.loads(os.environ["FIREBASE_SA"]),
    scopes=["https://www.googleapis.com/auth/firebase.database", "https://www.googleapis.com/auth/userinfo.email"])
creds.refresh(Request())
H = {"Authorization": "Bearer " + creds.token}

def get(path):
    r = requests.get(f"{DB}/{path}.json", headers=H, timeout=30); r.raise_for_status(); return r.json()
def put(path, val):
    requests.put(f"{DB}/{path}.json", headers=H, json=val, timeout=30).raise_for_status()
def delete(path):
    requests.delete(f"{DB}/{path}.json", headers=H, timeout=30).raise_for_status()

if not FORCE:
    if now.hour < 7:
        print("Trop tôt à Paris (", now.strftime("%H:%M"), "), rien à faire."); sys.exit(0)
    if get(f"mailsent/{today}"):
        print("Mails du", today, "déjà envoyés."); sys.exit(0)

subs = get("mailsubs") or {}
plans = get("plans") or {}

def fmt(m):
    h, r = divmod(int(m), 60)
    return (f"{h} h" + (f" {r:02d}" if r else "")) if h else f"{r} min"

def render(day):
    e = html.escape
    rows = "".join(f"""
      <tr><td style="padding:14px 0;border-top:1px solid #e8e8ed;vertical-align:top">
        <div style="font-weight:600;color:#1d1d1f;font-size:15px;line-height:1.35">{e(it['t'])}</div>
        <div style="color:#6e6e73;font-size:13px;line-height:1.45;margin-top:3px">{e(it.get('s',''))}</div></td>
      <td style="padding:14px 0 14px 12px;border-top:1px solid #e8e8ed;vertical-align:top;text-align:right;color:#6e6e73;font-size:13px;white-space:nowrap">{fmt(it['m'])}</td></tr>"""
        for it in day.get("it", []))
    label = day.get("l", today)
    body = f"""<!doctype html><html lang="fr"><body style="margin:0;background:#f5f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f5f5f7"><tr><td align="center" style="padding:28px 14px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border-radius:18px">
<tr><td style="padding:26px 26px 6px">
  <div style="color:#6e6e73;font-size:13px">{e(label[:1].upper() + label[1:])}</div>
  <div style="font-size:24px;font-weight:700;letter-spacing:-.02em;color:#1d1d1f;margin-top:2px">Ton programme · {fmt(day.get('m',0))}</div>
</td></tr>
<tr><td style="padding:6px 26px 4px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{rows}</table></td></tr>
<tr><td style="padding:16px 26px 26px">
  <a href="{e(SITE)}" style="display:inline-block;background:#0071e3;color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:11px 20px;border-radius:980px">Ouvrir Objectif DCG</a>
  <div style="color:#86868b;font-size:12px;line-height:1.5;margin-top:18px">Coche tes tâches dans l'onglet Planning : le programme des jours suivants s'adapte. Pour ne plus recevoir ce mail : Planning, puis « Ne plus recevoir le mail ».</div>
</td></tr></table></td></tr></table></body></html>"""
    text = f"{label}\nTon programme : {fmt(day.get('m',0))}\n\n" + "\n".join(
        f"- {it['t']} ({fmt(it['m'])})\n  {it.get('s','')}" for it in day.get("it", [])) + f"\n\n{SITE}\nPour ne plus recevoir ce mail : Planning, puis Ne plus recevoir le mail."
    return body, text

sent = skipped = 0
for code, sub in list(subs.items())[:MAX]:
    email = (sub or {}).get("e")
    plan = plans.get(code) or {}
    age = (now.timestamp() * 1000 - plan.get("upd", 0)) / 864e5
    if not email or age > STALE:
        delete(f"mailsubs/{code}"); delete(f"plans/{code}"); skipped += 1; continue
    day = (plan.get("days") or {}).get(today)
    if not day or not day.get("it"):
        skipped += 1; continue
    body, text = render(day)
    r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=30,
        headers={"api-key": BREVO, "accept": "application/json", "content-type": "application/json"},
        json={"sender": SENDER, "to": [{"email": email}],
              "subject": f"Ton programme du jour · {fmt(day.get('m',0))}",
              "htmlContent": body, "textContent": text, "tags": ["programme-du-jour"]})
    if r.ok: sent += 1
    else: print("Échec", code[:4] + "…", r.status_code, r.text[:200])

if not FORCE:
    put(f"mailsent/{today}", {"n": sent, "t": int(now.timestamp() * 1000)})
print(f"{today} : {sent} mail(s) envoyé(s), {skipped} ignoré(s).")
