#!/usr/bin/env python3
"""Backfill puntual: precio del cemento asfáltico PEN vigente en ene/feb 2026.
Durante ene/feb 2026 regía la lista del 27-may-2025 (no hubo listas ene/feb).
Lee ese PDF, extrae el PEN 40/50 a 120/150 (Carros Cisterna) y agrega los
puntos 2026-01-15 y 2026-02-15 a historico.json -> asfalto_petroperu."""
import io, json, re, sys, urllib.request, datetime as dt
import pdfplumber

PDF = "https://www.petroperu.com.pe/Storage/tbl_listas_de_precio/fld_1177_Archivo_file/1617-t7Cs1Ac7Sd3Hu3Q.pdf"

def main():
    req = urllib.request.Request(PDF, headers={"User-Agent":"Mozilla/5.0"})
    raw = urllib.request.urlopen(req, timeout=60).read()
    text = ""
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for pg in pdf.pages:
            text += (pg.extract_text() or "") + "\n"
    print("=== TEXTO (primeras 2500 chars) ===")
    print(text[:2500])
    # precios "xx.xx Soles/Galón"
    precios = re.findall(r"(\d+\.\d+)\s*Soles/?\s*Gal", text)
    print("=== PRECIOS Soles/Galón ===", precios)
    # intenta ubicar el primer precio (grado PEN más liviano suele ir primero)
    val = float(precios[0]) if precios else None
    print("=== PEN candidato ===", val)
    if val:
        h = json.load(open("historico.json"))
        serie = h.setdefault("asfalto_petroperu", [])
        existentes = {p["fecha"] for p in serie}
        for f in ("2026-01-15","2026-02-15"):
            if f not in existentes:
                serie.append({"fecha": f, "valor": round(val,4)})
        serie.sort(key=lambda p: p["fecha"])
        json.dump(h, open("historico.json","w"), ensure_ascii=False, indent=2)
        print("=== historico.json actualizado con ene/feb =", val)

if __name__ == "__main__":
    main()
