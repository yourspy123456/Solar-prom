"""
build_pvgis_table.py — สร้างตารางไฟที่ผลิตได้จาก PVGIS สำหรับฝังในเว็บ Solar Prom
ผลลัพธ์: pvgis_table.js (วางคู่กับ index.html) ไม่ต้องใช้ API Key และเว็บไม่ต้องเรียก PVGIS เอง

ข้อมูลที่ดึง (PVGIS v5.3 /PVcalc, peakpower = 1 kWp, loss = 14 %)
  1) กริดทั่วไทย: E_y ของแผงวางราบ (tilt 0) ทุก 0.5° พร้อมค่ารายเดือน E_m
  2) ตารางอัตราส่วน: E_y(tilt, aspect) / E_y(0, 0) ที่ละติจูดตัวแทน 3 จุด (ใต้ / กลาง / เหนือ)
     tilt 0–40 ทุก 5°, aspect -180..180 ทุก 45°  (aspect ของ PVGIS: 0 = ใต้, 90 = ตะวันตก, -90 = ตะวันออก)
เว็บคำนวณ:  E_y(ตำแหน่ง, tilt, aspect) = E_y_grid(ตำแหน่ง) × ratio(ละติจูด, tilt, aspect)

ค่า E_y จาก PVGIS รวมการสูญเสียทั้งหมดแล้ว (อุณหภูมิ, แสงน้อย, มุมตกกระทบ, สเปกตรัม + loss 14 %)
จึงใช้ได้ตรง ๆ ไม่ต้องคูณ PR ซ้ำ

วิธีใช้:
  python build_pvgis_table.py                  # กริด 0.5° (~530 จุด + 243 จุดตารางอัตราส่วน) ราว 10–15 นาที
  python build_pvgis_table.py --step 1.0       # ทดลองเร็ว ๆ
  python build_pvgis_table.py --out ../pvgis_table.js
ถ้าหลุดกลางทาง รันคำสั่งเดิมซ้ำจะทำต่อจากจุดเดิม (เก็บความคืบหน้าใน <out>.cache.json)
ต้องการแค่ Python 3.8+ ไม่ต้องติดตั้งไลบรารีเพิ่ม
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ใช้ใบรับรอง (certificate) ของ Windows/macOS แทนชุดของ Python
# แก้ปัญหา SSL: CERTIFICATE_VERIFY_FAILED  → ติดตั้งครั้งเดียว: python -m pip install truststore
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    truststore = None

API = "https://re.jrc.ec.europa.eu/api/v5_3/PVcalc"
LOSS = 14

LAT_MIN, LAT_MAX = 5.5, 20.5     # กรอบประเทศไทย
LON_MIN, LON_MAX = 97.5, 105.5
RATIO_SITES = [                  # ละติจูดตัวแทน (จุดบนบก) สำหรับตารางอัตราส่วน
    {"name": "south",  "lat": 7.0,   "lon": 100.5},   # หาดใหญ่
    {"name": "center", "lat": 13.75, "lon": 100.5},   # กรุงเทพฯ
    {"name": "north",  "lat": 18.8,  "lon": 99.0},    # เชียงใหม่
]
TILTS = list(range(0, 45, 5))
ASPECTS = list(range(-180, 181, 45))


def frange(start, stop, step):
    n = int(round((stop - start) / step))
    return [round(start + i * step, 4) for i in range(n + 1)]


def pvcalc(lat, lon, angle, aspect, retries=4):
    """คืน dict {E_y, E_m[12], l_total, db} หรือ None ถ้าจุดนั้นไม่มีข้อมูล (เช่น อยู่ในทะเล)"""
    q = urllib.parse.urlencode({
        "lat": lat, "lon": lon, "peakpower": 1, "loss": LOSS,
        "angle": angle, "aspect": aspect, "outputformat": "json",
    })
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(f"{API}?{q}", timeout=60) as r:
                d = json.load(r)
            fixed = d["outputs"]["totals"]["fixed"]
            monthly = sorted(d["outputs"]["monthly"]["fixed"], key=lambda m: m["month"])
            return {
                "E_y": round(fixed["E_y"], 1),
                "E_m": [round(m["E_m"], 1) for m in monthly],
                "l_total": round(fixed.get("l_total", 0), 2),
                "db": d.get("inputs", {}).get("meteo_data", {}).get("radiation_db", ""),
            }
        except urllib.error.HTTPError as e:
            if e.code == 400:               # PVGIS ตอบ 400 เมื่อจุดอยู่ในทะเล/นอกพื้นที่ข้อมูล
                return None
            err = e
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as e:
            err = e
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                sys.exit("\nเชื่อมต่อ PVGIS ไม่ได้: ตรวจใบรับรอง SSL ไม่ผ่าน\n"
                         "แก้โดยพิมพ์:  python -m pip install truststore\n"
                         "แล้วรันสคริปต์นี้ใหม่อีกครั้ง"
                         + ("" if truststore is None else "\n(ติดตั้ง truststore แล้วแต่ยังไม่ผ่าน: ลองปิดการสแกน HTTPS ของแอนตี้ไวรัส หรือเปลี่ยนไปใช้เน็ตบ้าน/มือถือ)"))
        wait = 2 ** attempt * 3
        print(f"  ! ({lat},{lon},{angle},{aspect}) {err} — รอ {wait}s", file=sys.stderr)
        time.sleep(wait)
    return None


def main():
    ap = argparse.ArgumentParser(description="สร้างตาราง PVGIS สำหรับเว็บ Solar Prom")
    ap.add_argument("--step", type=float, default=0.5, help="ระยะห่างกริด (องศา)")
    ap.add_argument("--out", default="pvgis_table.js", help="ไฟล์ผลลัพธ์ (.js)")
    ap.add_argument("--delay", type=float, default=0.15, help="หน่วงระหว่างคำขอ (วินาที) PVGIS จำกัด 30 ครั้ง/วินาที")
    args = ap.parse_args()

    cache_path = args.out + ".cache.json"
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
        print(f"ทำต่อจากเดิม: มีแล้ว {len(cache)} คำขอ")

    def get(lat, lon, angle, aspect):
        key = f"{lat},{lon},{angle},{aspect}"
        if key not in cache:
            cache[key] = pvcalc(lat, lon, angle, aspect)
            if len(cache) % 20 == 0:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(cache, f)
            time.sleep(args.delay)
        return cache[key]

    # ---- 1) ตารางอัตราส่วน tilt × aspect ----
    ratio_tables, db = [], ""
    for site in RATIO_SITES:
        base = get(site["lat"], site["lon"], 0, 0)
        if not base:
            sys.exit(f"ดึงค่าที่ {site['name']} ไม่ได้ ลองใหม่อีกครั้ง")
        db = base["db"] or db
        rows = []
        for t in TILTS:
            row = []
            for a in ASPECTS:
                r = base if t == 0 else get(site["lat"], site["lon"], t, a)
                row.append(round(r["E_y"] / base["E_y"], 4) if r else None)
            rows.append(row)
            print(f"[อัตราส่วน {site['name']}] tilt {t}°: {row}")
        ratio_tables.append({"lat": site["lat"], "E_y0": base["E_y"], "ratio": rows})

    # ---- 2) กริด E_y แนวราบทั่วไทย ----
    lats = frange(LAT_MIN, LAT_MAX, args.step)
    lons = frange(LON_MIN, LON_MAX, args.step)
    total, n = len(lats) * len(lons), 0
    ey, em, ltot = [], [], []
    for la in lats:
        r_ey, r_em = [], []
        for lo in lons:
            n += 1
            r = get(la, lo, 0, 0)
            r_ey.append(r["E_y"] if r else None)
            r_em.append(r["E_m"] if r else None)
            if r:
                ltot.append(r["l_total"])
            print(f"[กริด {n}/{total}] {la},{lo} -> {r['E_y'] if r else 'ไม่มีข้อมูล'}")
        ey.append(r_ey)
        em.append(r_em)

    table = {
        "meta": {
            "source": "PVGIS v5.3 PVcalc (JRC European Commission)",
            "radiation_db": db,
            "loss_pct": LOSS,
            "unit": "kWh/kWp/ปี (E_y), kWh/kWp/เดือน (E_m)",
            "step_deg": args.step, "lat_min": lats[0], "lon_min": lons[0],
            "n_lat": len(lats), "n_lon": len(lons),
            "tilts": TILTS, "aspects": ASPECTS,
            "avg_l_total_pct": round(sum(ltot) / len(ltot), 2) if ltot else None,
            "created": time.strftime("%Y-%m-%d"),
        },
        "ey0": ey,
        "em0": em,
        "ratio_sites": ratio_tables,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("// สร้างโดย tools/build_pvgis_table.py — อย่าแก้ด้วยมือ\n")
        f.write("window.PVGIS_TABLE = ")
        json.dump(table, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")
    if os.path.exists(cache_path):
        os.remove(cache_path)

    vals = [v for row in ey for v in row if v is not None]
    print(f"\nบันทึก {args.out} แล้ว: {len(vals)}/{total} จุดมีข้อมูล · ฐานข้อมูลแสง: {db}")
    if vals:
        print(f"E_y แนวราบ: ต่ำสุด {min(vals):.0f}  สูงสุด {max(vals):.0f}  เฉลี่ย {sum(vals)/len(vals):.0f} kWh/kWp/ปี")
        print("ค่าปกติของไทยราว 1,300–1,500 ถ้าห่างจากนี้มาก ให้ตรวจสอบก่อนใช้")


if __name__ == "__main__":
    main()
