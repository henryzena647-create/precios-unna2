#!/usr/bin/env python3
"""Reporte semanal de precios (lunes). Lee data.json y envía un resumen por
Power Automate (preferido) o SMTP de respaldo, a los mismos destinatarios de
las alertas. No depende del scraper: solo lee el data.json ya publicado."""
import json, os, ssl, smtplib, datetime as dt
from email.message import EmailMessage
from pathlib import Path

try:
    import requests
except Exception:
    requests = None

DASHBOARD_URL = "https://henryzena647-create.github.io/precios-unna2/"
BASE = Path(__file__).resolve().parent
DATA = BASE / "data.json"
CONFIG_ALERTAS = BASE / "config_alertas.json"
LOG = BASE / "reporte_semanal.log"

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT") or 587)
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
ALERTA_FROM = os.environ.get("ALERTA_EMAIL_FROM", SMTP_USER)


def log(msg):
    line = f"[{dt.datetime.now().isoformat(timespec='minutes')}] {msg}"
    print(line)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _cfg():
    try:
        return json.loads(CONFIG_ALERTAS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def destinatarios():
    dest = [x.strip() for x in os.environ.get("ALERTA_EMAIL_TO", "").split(",") if x.strip()]
    for e in _cfg().get("destinatarios", []):
        if e and e not in dest:
            dest.append(e)
    return dest


def destinatarios_cc():
    cc = [x.strip() for x in os.environ.get("ALERTA_EMAIL_CC", "").split(",") if x.strip()]
    for e in _cfg().get("cc", []):
        if e and e not in cc:
            cc.append(e)
    return cc


def webhook_url():
    return (os.environ.get("POWERAUTOMATE_URL", "").strip() or (_cfg().get("webhook_url") or "").strip())


def _planta_ref(plantas):
    """Diésel de referencia: Callao (abastece Ancón), luego Conchán, luego la primera."""
    for pat in ("callao", "conch"):
        for p in plantas:
            if pat in (p.get("planta", "").lower()):
                return p
    return plantas[0] if plantas else {}


def _pct(a, b):
    return ((b / a - 1) * 100) if (a and b) else 0.0


def cambios_semana(data):
    """Cambios de precio en los últimos 7 días, a partir de las series del timeline."""
    etq = {
        "diesel_petroperu": "Diésel · Petroperú (Callao)",
        "diesel_repsol":    "Diésel · Repsol",
        "asfalto_petroperu":"Cemento asfáltico · Petroperú",
        "asfalto_repsol":   "Cemento asfáltico · Repsol",
    }
    hoy = dt.date.fromisoformat(data["meta"]["fecha_datos"])
    out = []
    for s in data.get("timeline", {}).get("series", []):
        pts = sorted(s.get("puntos", []), key=lambda q: q["fecha"])
        if len(pts) < 2:
            continue
        ult = pts[-1]
        try:
            f = dt.date.fromisoformat(ult["fecha"][:10])
        except Exception:
            continue
        if (hoy - f).days <= 7:
            antes, ahora = pts[-2]["valor"], ult["valor"]
            if abs(ahora - antes) >= 0.0001:
                d = ahora - antes
                out.append((etq.get(s["clave"], s["clave"]), antes, ahora, d, ult["fecha"][:10]))
    return out


def construir(data):
    comb = data["combustible"]; asf = data["asfalto"]; py = data["proyeccion"]
    dp = _planta_ref(comb["petroperu"]["plantas"])
    d_petro = dp.get("diesel_uv")
    d_repsol = comb["repsol"]["plantas"][0]["diesel_uv"] if comb["repsol"]["plantas"] else None
    a_petro = asf["petroperu"]["items"][0]["precio"] if asf["petroperu"].get("items") else None
    a_repsol = asf["repsol"]["items"][0]["precio"] if asf["repsol"].get("items") else None
    bspot = py.get("brent_spot")
    bproj = py.get("brent_proj", [])
    bprojv = bproj[-1]["valor"] if bproj else None
    dproj = py.get("diesel_proj", []); aproj = py.get("asfalto_proj", [])
    dprojv = dproj[-1]["valor"] if dproj else None
    aprojv = aproj[-1]["valor"] if aproj else None
    cal = py.get("calib", {})
    fecha = data["meta"]["fecha_datos"]
    cambios = cambios_semana(data)

    def s2(v): return f"S/ {v:.2f}" if v is not None else "—"
    def u0(v): return f"US$ {v:.2f}" if v is not None else "—"
    def pc(a, b):
        p = _pct(a, b); fl = "▼" if p < 0 else "▲"
        return f"{fl} {abs(p):.1f}%"

    # ---- texto plano ----
    L = []
    L.append(f"REPORTE SEMANAL DE PRECIOS — CDA / UNNA Transporte")
    L.append(f"Datos al {fecha}")
    L.append("")
    L.append("PRECIOS DE LISTA VIGENTES (S/ galón)")
    L.append(f"  Diésel B5 UV S-50   Petroperú (Callao): {s2(d_petro)}   |  Repsol: {s2(d_repsol)}")
    L.append(f"  Cemento asfáltico   Petroperú (PEN):    {s2(a_petro)}   |  Repsol (CA 60/70): {s2(a_repsol)}")
    L.append("")
    L.append("CAMBIOS EN LA ÚLTIMA SEMANA")
    if cambios:
        for nom, antes, ahora, d, f in cambios:
            L.append(f"  {nom}: {s2(antes)} -> {s2(ahora)} ({'+' if d>=0 else ''}{d:.2f})  [{f}]")
    else:
        L.append("  Sin cambios esta semana (precios de lista se mantienen).")
    L.append("")
    L.append("CRUDO BRENT Y PROYECCIÓN A 6 MESES")
    L.append(f"  Brent: {u0(bspot)} -> {u0(bprojv)} ({pc(bspot, bprojv)})")
    L.append(f"  Diésel:  {s2(d_petro)} -> {s2(dprojv)} ({pc(d_petro, dprojv)})   [elasticidad {py.get('elas_diesel')}, R² {cal.get('r2_diesel')}]")
    L.append(f"  Asfalto: {s2(a_petro)} -> {s2(aprojv)} ({pc(a_petro, aprojv)})   [elasticidad {py.get('elas_asf')}, R² {cal.get('r2_asf')}]")
    L.append("")
    L.append(f"Dashboard completo: {DASHBOARD_URL}")
    L.append("")
    L.append("Generado automáticamente los lunes por el servicio de precios (CDA / UNNA Transporte).")
    texto = "\n".join(L)

    # ---- HTML ----
    def fila(nom, pp, rp):
        return f'<tr><td style="padding:6px 10px;border-bottom:1px solid #eee">{nom}</td><td style="padding:6px 10px;border-bottom:1px solid #eee;text-align:right"><b>{pp}</b></td><td style="padding:6px 10px;border-bottom:1px solid #eee;text-align:right">{rp}</td></tr>'
    camb_html = "".join(
        f'<li>{nom}: {s2(antes)} → <b>{s2(ahora)}</b> ({"+" if d>=0 else ""}{d:.2f})</li>'
        for nom, antes, ahora, d, f in cambios
    ) or "<li>Sin cambios esta semana (los precios de lista se mantienen).</li>"
    html = f"""<div style="font-family:Segoe UI,Arial,sans-serif;max-width:640px;color:#1b2430">
      <h2 style="margin:0 0 2px">Reporte semanal de precios</h2>
      <div style="color:#6b7785;font-size:13px;margin-bottom:16px">CDA / UNNA Transporte · datos al {fecha}</div>
      <h3 style="margin:14px 0 6px;font-size:15px">Precios de lista vigentes (S/ galón)</h3>
      <table style="border-collapse:collapse;width:100%;font-size:14px">
        <tr><th style="text-align:left;padding:6px 10px;border-bottom:2px solid #ccc">Producto</th><th style="text-align:right;padding:6px 10px;border-bottom:2px solid #ccc">Petroperú</th><th style="text-align:right;padding:6px 10px;border-bottom:2px solid #ccc">Repsol</th></tr>
        {fila("Diésel B5 UV S-50 (Callao)", s2(d_petro), s2(d_repsol))}
        {fila("Cemento asfáltico PEN", s2(a_petro), s2(a_repsol))}
      </table>
      <h3 style="margin:18px 0 6px;font-size:15px">Cambios en la última semana</h3>
      <ul style="margin:4px 0 0;padding-left:20px;font-size:14px">{camb_html}</ul>
      <h3 style="margin:18px 0 6px;font-size:15px">Crudo Brent y proyección a 6 meses</h3>
      <table style="border-collapse:collapse;width:100%;font-size:14px">
        <tr><td style="padding:6px 10px;border-bottom:1px solid #eee">Brent (EIA)</td><td style="padding:6px 10px;border-bottom:1px solid #eee;text-align:right">{u0(bspot)} → <b>{u0(bprojv)}</b> ({pc(bspot,bprojv)})</td></tr>
        <tr><td style="padding:6px 10px;border-bottom:1px solid #eee">Diésel proyectado <span style="color:#6b7785">· e {py.get('elas_diesel')} (R² {cal.get('r2_diesel')})</span></td><td style="padding:6px 10px;border-bottom:1px solid #eee;text-align:right">{s2(d_petro)} → <b>{s2(dprojv)}</b> ({pc(d_petro,dprojv)})</td></tr>
        <tr><td style="padding:6px 10px;border-bottom:1px solid #eee">Asfalto proyectado <span style="color:#6b7785">· e {py.get('elas_asf')} (R² {cal.get('r2_asf')})</span></td><td style="padding:6px 10px;border-bottom:1px solid #eee;text-align:right">{s2(a_petro)} → <b>{s2(aprojv)}</b> ({pc(a_petro,aprojv)})</td></tr>
      </table>
      <p style="margin:18px 0 6px"><a href="{DASHBOARD_URL}" style="background:#E9A020;color:#10161F;padding:9px 16px;border-radius:8px;text-decoration:none;font-weight:700">Abrir el dashboard completo →</a></p>
      <div style="color:#8a95a1;font-size:12px;margin-top:14px">Generado automáticamente los lunes por el servicio de precios (CDA / UNNA Transporte). La proyección es un escenario de planificación (elasticidad calibrada con la data real), no un pronóstico de mercado.</div>
    </div>"""
    fecha_txt = dt.date.fromisoformat(fecha).strftime("%d-%m-%Y")
    asunto = f"[Precios UNNA] Reporte semanal · {fecha_txt}"
    return asunto, texto, html


def enviar(asunto, texto, html):
    to = destinatarios()
    cc = [c for c in destinatarios_cc() if c not in to]
    if not to and not cc:
        log("Sin destinatarios (ALERTA_EMAIL_TO / ALERTA_EMAIL_CC / config). Reporte generado, sin enviar.")
        print("\n" + texto)
        return
    etiqueta = f"PARA {', '.join(to) or '—'}" + (f"  CC {', '.join(cc)}" if cc else "")
    # 1) Power Automate
    url = webhook_url()
    if url and requests:
        try:
            requests.post(url, json={
                "asunto": asunto,
                "cuerpo": texto,
                "cuerpo_html": html,
                "destinatarios": ";".join(to),
                "cc": ";".join(cc),
            }, timeout=30)
            log(f"Enviado por Power Automate · {etiqueta}")
            return
        except Exception as e:
            log(f"Power Automate falló ({e}); intento SMTP.")
    # 2) SMTP
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS):
        log("Sin Power Automate ni SMTP configurados: reporte generado, sin enviar.")
        return
    try:
        msg = EmailMessage()
        msg["Subject"] = asunto
        msg["From"] = ALERTA_FROM
        if to: msg["To"] = ", ".join(to)
        if cc: msg["Cc"] = ", ".join(cc)
        msg.set_content(texto)
        msg.add_alternative(html, subtype="html")
        ctx = ssl.create_default_context()
        if SMTP_PORT == 465:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx) as s:
                s.login(SMTP_USER, SMTP_PASS); s.send_message(msg)
        else:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as s:
                s.starttls(context=ctx); s.login(SMTP_USER, SMTP_PASS); s.send_message(msg)
        log(f"Correo enviado · {etiqueta}")
    except Exception as e:
        log(f"No se pudo enviar el correo: {e}")


def main():
    if not DATA.exists():
        log("No existe data.json; nada que reportar.")
        return
    data = json.loads(DATA.read_text(encoding="utf-8"))
    asunto, texto, html = construir(data)
    enviar(asunto, texto, html)


if __name__ == "__main__":
    main()
