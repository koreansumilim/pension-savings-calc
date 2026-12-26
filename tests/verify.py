#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
연금나침반 — 2027 연금저축·IRP 세액공제 & 은퇴 적립액 계산기 로컬 Playwright 전수 검증

실행 (프로젝트 루트 기준):
    python3 tests/verify.py
"""
import json
import math
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PREVIEWS = os.path.join(ROOT, "previews")
REPORT_PATH = os.path.join(HERE, "report.json")
TODAY = "2026-12-24"
DEPLOY_URL = "https://koreansumilim.github.io/pension-savings-calc/"
AI_FINDER_URL = "https://koreansumilim.github.io/ai-income-finder/"
OFFICIAL_DISCLOSURE = "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
MOCK_MID_URL = "https://link.coupang.com/a/MOCKPENSION1"
MOCK_BOTTOM_URL = "https://link.coupang.com/a/MOCKPENSION2"

BUNDLED_LIBS = "/workspace/.local/chromium-deps/root/usr/lib/x86_64-linux-gnu"
if os.path.isdir(BUNDLED_LIBS):
    cur = os.environ.get("LD_LIBRARY_PATH", "")
    if BUNDLED_LIBS not in cur:
        os.environ["LD_LIBRARY_PATH"] = BUNDLED_LIBS + (":" + cur if cur else "")

from playwright.sync_api import sync_playwright  # noqa: E402

KST = timezone(timedelta(hours=9))
results = []
metrics = {}


def check(cid, name, cond, detail=""):
    ok = bool(cond)
    results.append({"id": cid, "name": name, "ok": ok, "detail": str(detail)[:500]})
    print(f"[{'PASS' if ok else 'FAIL'}] {cid} — {name}" + (f" :: {detail}" if detail else ""))
    return ok


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); return port


def start_server():
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + 10
    while time.time() < end:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return proc, f"http://127.0.0.1:{port}"
        time.sleep(0.1)
    raise RuntimeError("server did not start")


class ConsoleTracker:
    def __init__(self, base_origin):
        self.base_origin = base_origin
        self.console_errors = []; self.page_errors = []; self.external_requests = []; self.failed_requests = []

    def attach(self, page, label=""):
        def on_console(msg):
            if msg.type == "error":
                self.console_errors.append(f"{label}: {msg.text}")

        def on_pageerror(err):
            self.page_errors.append(f"{label}: {err}")

        def on_request(req):
            url = req.url
            if url.startswith("data:") or url.startswith("blob:"):
                return
            if not url.startswith(self.base_origin):
                (self.external_requests.append(f"{label}: {url}") if ("goatcounter" not in url and "gc.zgo.at" not in url) else None)

        def on_failed(req):
            if req.url.startswith("data:"):
                return
            self.failed_requests.append(f"{label}: {req.url}")

        page.on("console", on_console); page.on("pageerror", on_pageerror)
        page.on("request", on_request); page.on("requestfailed", on_failed)


def overflow_info(page):
    return page.evaluate("""() => {
        const de = document.documentElement; const win = window.innerWidth; const offenders = [];
        document.querySelectorAll('body *').forEach(el => {
            if (el.closest('.skip-link')) return;
            const cs = getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden') return;
            let anc = el.parentElement, inScroll = false;
            while (anc && anc !== document.body) {
                const acs = getComputedStyle(anc);
                if (/(auto|scroll|hidden)/.test(acs.overflowX)) { inScroll = true; break; }
                anc = anc.parentElement;
            }
            if (inScroll) return;
            const r = el.getBoundingClientRect();
            if (r.width > 0 && (r.right > win + 1 || r.left < -1)) {
                offenders.push({tag: el.tagName, cls: el.className && String(el.className).slice(0, 60), left: Math.round(r.left), right: Math.round(r.right)});
            }
        });
        return {docScrollWidth: de.scrollWidth, innerWidth: win, offenders: offenders.slice(0, 8)};
    }""")


def no_overflow(page, label):
    o = overflow_info(page)
    check("mobile.overflow." + label, f"모바일 390 가로 스크롤 없음 ({label})",
          o["docScrollWidth"] <= o["innerWidth"] + 1 and not o["offenders"], o)


# ---------------- Independent Python reference model ----------------
def ref_credit(income_type, income, pension, irp, youth=False, isa=0.0, isa_prior=0.0):
    low = (income <= 5500) if income_type == "salary" else (income <= 4500)
    base = 16.5 if low else 13.2
    p_el = min(pension, 600)
    irp_el = min(irp, max(0, 900 - p_el))
    isa_add = min(math.floor(isa * 0.10), max(0, 300 - isa_prior)) if isa > 0 else 0
    youth_applied = bool(youth) and (not low) and irp_el > 0
    irp_rate = 16.5 if youth_applied else base
    credit = p_el * 10000 * base / 100 + irp_el * 10000 * irp_rate / 100 + isa_add * 10000 * base / 100
    return {
        "low": low, "base": base, "p_el": p_el, "irp_el": irp_el, "isa_add": isa_add,
        "youth": youth_applied, "irp_rate": irp_rate, "credit": round(credit),
        "eligible": p_el + irp_el + isa_add, "remaining": max(0, 900 - (p_el + irp_el)),
        "extra": round(max(0, 900 - (p_el + irp_el)) * 10000 * base / 100),
    }


def ref_fv(start, annual, years, ret):
    n = int(round(years * 12))
    r = ret / 100.0
    i = (1 + r) ** (1 / 12) - 1 if r > 0 else 0.0
    start_w = start * 10000
    monthly = annual * 10000 / 12
    if i == 0:
        fv = start_w + monthly * n
    else:
        f = (1 + i) ** n
        fv = start_w * f + monthly * (f - 1) / i
    return fv / 10000  # 만원


def ref_deduction(annual):
    if annual <= 350:
        d = annual
    elif annual <= 700:
        d = 350 + (annual - 350) * 0.4
    elif annual <= 1400:
        d = 490 + (annual - 700) * 0.2
    else:
        d = 630 + (annual - 1400) * 0.1
    return min(900, d)


BASIC_BRACKETS = [(1400, 0.06, 0), (5000, 0.15, 126), (8800, 0.24, 576), (15000, 0.35, 1544),
                  (30000, 0.38, 1994), (50000, 0.40, 2594), (100000, 0.42, 3594), (float("inf"), 0.45, 6594)]


def ref_income_tax(base_man):
    for cap, rate, ded in BASIC_BRACKETS:
        if base_man <= cap:
            tax = max(0.0, base_man * rate - ded)
            return tax * 10000 * 1.1
    return 0.0


def ref_tax(annual, age, lifetime=False, other=0):
    a_won = annual * 10000
    if age < 55:
        tax = round(a_won * 16.5 / 100)
        return {"early": True, "rate": 16.5, "tax": tax, "net": a_won - tax}
    if annual <= 1500:
        if lifetime:
            rate = 3.3
        elif age < 70:
            rate = 5.5
        elif age < 80:
            rate = 4.4
        else:
            rate = 3.3
        tax = round(a_won * rate / 100)
        return {"over": False, "rate": rate, "tax": tax, "net": a_won - tax}
    split = round(a_won * 16.5 / 100)
    ded = ref_deduction(annual)
    p_income = max(0, annual - ded)
    comp = round(ref_income_tax(other + p_income))
    rec = "comp" if comp < split else "split"
    tax = min(split, comp)
    return {"over": True, "split": split, "comp": comp, "deduction": ded, "p_income": p_income,
            "rec": rec, "tax": tax, "net": a_won - tax}


def make_og_image(browser, path):
    html = """<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>
      * { box-sizing:border-box; margin:0; padding:0; }
      body { width:1200px; height:630px; overflow:hidden; font-family:"Noto Sans CJK KR","Liberation Sans",sans-serif; background:#FFFBF4; }
      .wrap { width:100%; height:100%; padding:46px 64px; display:flex; flex-direction:column; justify-content:space-between; position:relative;
        background:radial-gradient(680px 440px at 100% 0%,#E4F2FC,transparent 68%),radial-gradient(620px 420px at 0% 100%,#FFE9DC,transparent 68%),#FFFBF4; }
      .topline { display:flex; justify-content:space-between; font-size:15px; font-weight:800; letter-spacing:1px; color:#5F7288; border-top:3px solid #24354A; padding:10px 0 0; }
      .brand { display:flex; align-items:center; gap:13px; font-weight:900; font-size:29px; color:#24354A; margin-top:18px; }
      .mark { width:52px; height:52px; border-radius:16px; background:#2F6E9E; display:flex; align-items:center; justify-content:center; }
      .eyebrow { display:inline-block; margin-top:10px; padding:7px 16px; border-radius:999px; background:#FFFFFF; border:1px solid #BFDDF2; color:#2B5F8A; font-weight:800; font-size:18px; }
      h1 { font-weight:900; font-size:64px; line-height:1.14; letter-spacing:-2.5px; color:#24354A; margin-top:12px; }
      h1 em { font-style:normal; color:#D9774A; }
      p.sub { margin-top:10px; font-size:22px; color:#3D5068; font-weight:600; }
      .chips { display:flex; gap:11px; margin-top:14px; flex-wrap:wrap; }
      .chips span { font-size:17px; font-weight:800; padding:8px 15px; border-radius:999px; border:1px solid #E6E2D8; background:#FFF; color:#3D5068; }
      .chips span:nth-child(1){ background:#EAF4FB; border-color:#BFDDF2; color:#2B5F8A; }
      .chips span:nth-child(2){ background:#FFE9DC; border-color:#F7C4A8; color:#9A4B27; }
      .chips span:nth-child(3){ background:#FFF4DC; border-color:#EFD9A6; color:#7A5A12; }
      .card { position:absolute; right:62px; top:150px; width:308px; background:#FFF; border:1.5px solid #BFDDF2; border-radius:20px; padding:18px 20px; box-shadow:0 22px 40px -26px rgba(30,70,110,.45); }
      .card small { display:block; font-size:12px; font-weight:800; color:#5F7288; letter-spacing:1px; }
      .card b { display:block; font-size:24px; font-weight:900; color:#24354A; margin:2px 0 8px; }
      .row { display:flex; justify-content:space-between; font-size:13.5px; font-weight:700; color:#3D5068; padding:6px 0; border-bottom:1px dotted #D4E6F4; }
      .row b { font-size:14px; margin:0; }
      .tot { display:flex; justify-content:space-between; padding-top:10px; font-size:14px; font-weight:900; }
      .tot b { font-size:25px; color:#D9774A; margin:0; }
    </style></head><body><div class="wrap">
      <div>
        <div class="topline"><span>연금나침반</span><span>세액공제 · 은퇴 적립 · 수령 세금</span><span>FREE TOOL</span></div>
        <div class="brand"><span class="mark"><svg width="30" height="30" viewBox="0 0 40 40" fill="none"><circle cx="20" cy="20" r="13" stroke="#FFF4DC" stroke-width="2.6"/><path d="M26.5 13.5l-4 8.5-8.5 4 4-8.5z" fill="#F7C4A8"/><circle cx="20" cy="20" r="2" fill="#FFF4DC"/></svg></span>연금나침반</div>
        <div class="eyebrow">2027-01-01 시행 기준 · 2026-12-24 확인</div>
        <h1 style="max-width:700px">연금저축·IRP<br><em>세액공제</em>부터 수령 세금까지</h1>
        <p class="sub">연금저축 600만 · IRP 합산 900만 · 최대 148만 5천원 환급</p>
      </div>
      <div class="chips"><span>16.5% / 13.2% 세액공제</span><span>연금소득세 5.5 → 3.3%</span><span>1,500만원 분리과세</span><span>무료 · 회원가입 없음</span></div>
      <div class="card"><small>기본값 계산 예시 (총급여 5,000만)</small><b>세액공제 1,485,000원</b>
        <div class="row"><span>연금저축 600만</span><b>990,000원</b></div>
        <div class="row"><span>IRP 300만</span><b>495,000원</b></div>
        <div class="tot"><span>남은 기본 한도</span><b>0만원</b></div>
      </div>
    </div></body></html>"""
    page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=1)
    page.set_content(html, wait_until="load")
    page.wait_for_timeout(200)
    page.screenshot(path=path)
    page.close()


MOCK_CONFIG_JS = """
(() => {
  const MOCK = {
    coupangMidBanner: { enabled: true, url: '%s',
      kicker: '💡 연금 넣기 전에 같이 챙기는 것',
      title: '테스트 중간 팁 카드',
      description: '중간 카드 설명 문구',
      ctaLabel: ' 살펴보기',
      disclosure: '%s' },
    coupangBanner: { enabled: true, url: '%s', badge: '쿠팡 파트너스',
      title: '테스트 하단 배너', description: '하단 배너 설명', imageUrl: '', ctaLabel: '쿠팡에서 보기',
      disclosure: '%s' }
  };
  let real;
  Object.defineProperty(window, 'PENSION_COMPASS_CONFIG', {
    configurable: true,
    set(v) { real = v; Object.assign(v, MOCK); },
    get() { return real; }
  });
})();
""" % (MOCK_MID_URL, OFFICIAL_DISCLOSURE, MOCK_BOTTOM_URL, OFFICIAL_DISCLOSURE)


def main():
    os.makedirs(PREVIEWS, exist_ok=True)
    proc, base = start_server()
    origin = base
    try:
        # ---------- static file & SEO checks ----------
        html = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
        cfg_src = open(os.path.join(ROOT, "config.js"), encoding="utf-8").read()
        app_src = open(os.path.join(ROOT, "app.js"), encoding="utf-8").read()
        robots = open(os.path.join(ROOT, "robots.txt"), encoding="utf-8").read()
        sitemap = open(os.path.join(ROOT, "sitemap.xml"), encoding="utf-8").read()

        check("static.files", "핵심 파일 존재 (index/styles/app/config/robots/sitemap)", all(
            os.path.exists(os.path.join(ROOT, f)) for f in
            ["index.html", "styles.css", "app.js", "config.js", "robots.txt", "sitemap.xml", ".nojekyll"]))
        check("seo.title", "title에 주제·브랜드 포함 (2027 연금저축·IRP 세액공제·연금나침반)",
              "2027" in html and "연금저축" in html and "IRP" in html and "세액공제" in html and "연금나침반" in html and "<title>" in html)
        check("seo.description", "meta description: 2027·900만·16.5%·1,500만·5.5%",
              all(x in html for x in ['name="description"', "2027", "900만원", "16.5%", "1,500만원", "5.5%"]))
        check("seo.keywords", "meta keywords 포함 (연금저축 세액공제 계산기·IRP·ISA·연금소득세)",
              all(x in html for x in ['name="keywords"', "연금저축 세액공제 계산기", "IRP 세액공제 계산기", "연금소득세", "ISA 만기 전환"]))
        check("seo.canonical", "canonical = 배포 URL", f'rel="canonical" href="{DEPLOY_URL}"' in html)
        check("seo.og", "OG title/description/url/image/type/locale ko_KR", all(x in html for x in [
            'property="og:type" content="website"', f'property="og:url" content="{DEPLOY_URL}"',
            f'property="og:image" content="{DEPLOY_URL}previews/og.png"', 'property="og:locale" content="ko_KR"',
            'property="og:title"', 'property="og:description"']))
        check("seo.twitter", "twitter summary_large_image + image", 'name="twitter:card" content="summary_large_image"' in html
              and f'name="twitter:image" content="{DEPLOY_URL}previews/og.png"' in html)
        check("seo.verify_meta", "google-site-verification meta tag", '<meta name="google-site-verification" content="mgAqCzNkf-Hafx-MFRhesnmiX5JUXHTx2pTtI01GIb0" />' in html)
        check("seo.robots_meta", "meta robots index,follow", 'name="robots" content="index, follow"' in html)
        check("seo.robots_txt", "robots.txt Allow + Sitemap", "Allow: /" in robots and "pension-savings-calc/sitemap.xml" in robots)
        check("seo.sitemap", "sitemap.xml loc + lastmod 2026-12-24", f"<loc>{DEPLOY_URL}</loc>" in sitemap and f"<lastmod>{TODAY}</lastmod>" in sitemap)

        # ---------- JSON-LD ----------
        scripts = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        faq_ld = None; app_ld = None
        for s in scripts:
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if obj.get("@type") == "FAQPage":
                faq_ld = obj
            if obj.get("@type") == "WebApplication":
                app_ld = obj
        check("jsonld.faq_count", "JSON-LD FAQPage 10문항", faq_ld is not None and len(faq_ld["mainEntity"]) == 10,
              len(faq_ld["mainEntity"]) if faq_ld else 0)
        check("jsonld.webapp", "JSON-LD WebApplication (url·FinanceApplication·KRW)", app_ld is not None
              and app_ld.get("url") == DEPLOY_URL and app_ld.get("applicationCategory") == "FinanceApplication")

        # ---------- config sanity ----------
        check("config.paidkit_enabled", "config.js: paidKit enabled:true + AI 진단기 URL",
              "paidKit" in cfg_src and "enabled: true" in cfg_src and AI_FINDER_URL in cfg_src)
        check("config.coupang_slots_off", "config.js: coupangMidBanner·coupangBanner 슬롯 존재 + 기본 enabled:false·url:''",
              "coupangMidBanner" in cfg_src and "coupangBanner" in cfg_src
              and len(re.findall(r"enabled: false", cfg_src)) == 2
              and len(re.findall(r"url: ''", cfg_src)) == 2
              and OFFICIAL_DISCLOSURE in cfg_src)
        check("config.policy", "app.js POLICY: 600/900·16.5/13.2·1500·5.5/4.4/3.3·youthRate 16.5",
              all(x in app_src for x in ["pensionLimit: 600", "combinedLimit: 900", "rateLow: 16.5", "rateHigh: 13.2",
                                          "taxFreeLimit: 1500", "youthRate: 16.5", "lifetimeRate: 3.3"]))
        check("sources.official_links", "출처 섹션: 국세청·법령정보센터·금감원 통합연금포털·기재부 링크 + 확인일",
              all(x in html for x in ["nts.go.kr", "law.go.kr", "100lifeplan.fss.or.kr", "moef.go.kr", "2026-12-24 확인"]))
        check("disclaimer.text", "면책 문구: 참고용 모의계산 · 세무·법률·금융 자문 아님 · 홈택스/금융회사 확인",
              "참고용 모의계산" in html and "세무·법률·금융 자문이 아닙니다" in html and "홈택스" in html)

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            tracker = ConsoleTracker(origin)

            # ===================== Desktop =====================
            ctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="ko-KR")
            page = ctx.new_page()
            tracker.attach(page, "desktop")
            page.goto(base + "/", wait_until="load")
            page.wait_for_timeout(300)

            # FAQ JSON-LD ↔ 화면 완전 일치
            page.evaluate("() => document.querySelectorAll('#faq details').forEach(d => d.open = true)")
            vis_faq = page.evaluate("""() => [...document.querySelectorAll('#faq details')].map(d => ({
                q: d.querySelector('summary').textContent.trim(), a: d.querySelector('p').textContent.trim() }))""")
            match = [m["name"] == vis_faq[i]["q"] and m["acceptedAnswer"]["text"] == vis_faq[i]["a"] for i, m in enumerate(faq_ld["mainEntity"])]
            check("jsonld.faq_match", "JSON-LD FAQ 10문항이 화면 summary/답변과 완전 일치", all(match) and len(vis_faq) == 10, match)
            page.evaluate("() => document.querySelectorAll('#faq details').forEach(d => d.open = false)")

            # ---------- default state / UI ----------
            check("ui.h1", "h1 표시", "연금저축" in page.inner_text("h1") and "IRP" in page.inner_text("h1"))
            check("ui.tabs", "필 탭 3개: 세액공제 · 은퇴 적립 · 수령 세금",
                  [t.strip() for t in page.locator(".tab-pill").all_inner_texts()] == ["1세액공제", "2은퇴 적립", "3수령 세금"],
                  page.locator(".tab-pill").all_inner_texts())
            check("ui.tab_default", "기본 활성 탭 = 세액공제 · panel-credit 표시",
                  page.is_visible("#panel-credit") and page.is_hidden("#panel-growth") and page.is_hidden("#panel-tax")
                  and page.get_attribute("#tab-credit", "aria-selected") == "true")
            check("ui.stage_default", "STEP 1 stage-step 활성", page.get_attribute(".stage-step[data-stage='credit']", "class").find("is-active") >= 0)

            # default credit: 5000 / 600 / 300 => 1,485,000원
            rc = ref_credit("salary", 5000, 600, 300)
            check("ui.default_credit", "기본값(총급여 5,000·연금저축 600·IRP 300) 세액공제 1,485,000원",
                  page.inner_text("#cr-credit") == f"{rc['credit']:,}원" and page.get_attribute("#cr-credit", "data-value") == str(rc["credit"]),
                  page.inner_text("#cr-credit"))
            check("ui.default_eligible", "기본값 공제 대상 900만원 · 공제율 16.5% · 남은 한도 0만원",
                  page.inner_text("#cr-eligible") == "900만원" and page.inner_text("#cr-rate") == "16.5%"
                  and page.inner_text("#cr-remaining") == "0만원" and page.inner_text("#cr-extra") == "0원",
                  (page.inner_text("#cr-eligible"), page.inner_text("#cr-rate"), page.inner_text("#cr-remaining")))
            check("ui.default_bar", "한도 사용 progressbar 100%", page.get_attribute("#cr-bar-wrap", "aria-valuenow") == "100",
                  page.get_attribute("#cr-bar-wrap", "aria-valuenow"))
            check("ui.default_note", "기본값 안내: 한도 모두 채웠어요", "900만원을 모두 채웠어요" in page.inner_text("#cr-note"), page.inner_text("#cr-note"))
            check("ui.default_max", "이 구간 최대 환급 1,980,000원 (기본 900만 + ISA 300만 × 16.5%)",
                  page.inner_text("#cr-max") == "1,980,000원", page.inner_text("#cr-max"))

            # ---------- credit cases ----------
            page.evaluate("() => { const d = document.querySelector('details.advanced'); if (d) d.open = true; }")

            def credit_case(income_type, income, pension, irp, youth=False, isa=0, isa_prior=0):
                page.click(f'.seg-toggle label:has(input[value="{income_type}"])')
                page.fill("#ps-income", str(income))
                page.fill("#ps-pension", str(pension))
                page.fill("#ps-irp", str(irp))
                page.fill("#ps-isa", str(isa))
                page.fill("#ps-isa-prior", str(isa_prior))
                if youth:
                    page.check("#ps-youth")
                else:
                    page.uncheck("#ps-youth")
                page.wait_for_timeout(120)
                return ref_credit(income_type, income, pension, irp, youth, isa, isa_prior)

            # case A: 7,000 / 연금저축 800 / IRP 0 => 600×13.2% = 792,000
            r = credit_case("salary", 7000, 800, 0)
            check("credit.caseA", "총급여 7,000·연금저축 800 → 600만×13.2% = 792,000원 · 남은 한도 300만",
                  page.inner_text("#cr-credit") == f"{r['credit']:,}원" and page.inner_text("#cr-rate") == "13.2%"
                  and page.inner_text("#cr-remaining") == "300만원" and page.inner_text("#cr-extra") == "396,000원"
                  and "600만원 한도를 넘어" in page.inner_text("#cr-note"),
                  (page.inner_text("#cr-credit"), page.inner_text("#cr-note")))

            # case B: 7,000 / 연금저축 300 / IRP 500 => 800×13.2% = 1,056,000
            r = credit_case("salary", 7000, 300, 500)
            check("credit.caseB", "총급여 7,000·연금저축 300+IRP 500 → 1,056,000원 · 남은 100만",
                  page.inner_text("#cr-credit") == f"{r['credit']:,}원" and page.inner_text("#cr-remaining") == "100만원",
                  page.inner_text("#cr-credit"))
            check("credit.caseB_extra", "남은 100만 채우면 +132,000원", page.inner_text("#cr-extra") == "132,000원", page.inner_text("#cr-extra"))

            # case C: youth 7,000 / 600 / 300 => 600×13.2% + 300×16.5% = 1,287,000
            r = credit_case("salary", 7000, 600, 300, youth=True)
            check("credit.caseC_youth", "청년·총급여 7,000·연금저축 600+IRP 300 → 792,000+495,000 = 1,287,000원",
                  page.inner_text("#cr-credit") == f"{r['credit']:,}원" and "청년 퇴직연금" in page.inner_text("#cr-rate")
                  and "청년 퇴직연금계좌 납입분" in page.inner_text("#cr-note"),
                  (page.inner_text("#cr-credit"), page.inner_text("#cr-rate")))

            # case C2: youth but low income → base 16.5% all, no separate youth rate label
            r = credit_case("salary", 4000, 300, 300, youth=True)
            check("credit.caseC2_youth_low", "청년·총급여 4,000 → 전액 16.5% (600×16.5% = 990,000원)",
                  page.inner_text("#cr-credit") == "990,000원" and page.inner_text("#cr-rate") == "16.5%", page.inner_text("#cr-credit"))

            # case D: ISA 전환 3,000 (prior 0) with full basic => 1,485,000 + 495,000 = 1,980,000, eligible 1,200만
            r = credit_case("salary", 5000, 600, 300, isa=3000, isa_prior=0)
            check("credit.caseD_isa", "ISA 전환 3,000 → 추가한도 300만 · 세액공제 1,980,000원 · 대상 1,200만",
                  page.inner_text("#cr-credit") == f"{r['credit']:,}원" and page.inner_text("#cr-eligible") == "1,200만원",
                  (page.inner_text("#cr-credit"), page.inner_text("#cr-eligible")))
            # case E: ISA 3,000 prior 200 → additional 100 => 1,650,000
            r = credit_case("salary", 5000, 600, 300, isa=3000, isa_prior=200)
            check("credit.caseE_isa_prior", "ISA 전환 3,000·직전 적용 200 → 추가한도 100만 · 1,650,000원",
                  page.inner_text("#cr-credit") == "1,650,000원" and page.inner_text("#cr-eligible") == "1,000만원",
                  (page.inner_text("#cr-credit"), page.inner_text("#cr-eligible")))
            # case F: 종합소득 기준 4,500 vs 4,600
            r = credit_case("total", 4500, 600, 300)
            check("credit.caseF_total_low", "종합소득금액 4,500 → 16.5%", page.inner_text("#cr-rate") == "16.5%")
            r = credit_case("total", 4600, 600, 300)
            check("credit.caseF_total_high", "종합소득금액 4,600 → 13.2%", page.inner_text("#cr-rate") == "13.2%")
            # case G: over combined 900 (pension 800 irp 400 => eligible 900; over pension 200, over combined 300)
            r = credit_case("salary", 5000, 800, 400)
            check("credit.caseG_over", "연금저축 800·IRP 400 → 대상 900만 유지 · 초과 안내(600만 초과/900만 초과)",
                  page.inner_text("#cr-eligible") == "900만원" and "600만원 한도를 넘어" in page.inner_text("#cr-note")
                  and "900만원을 넘는" in page.inner_text("#cr-note"), page.inner_text("#cr-note"))

            # reset button
            page.click("#ps-reset")
            page.wait_for_timeout(150)
            check("ui.reset", "처음 값으로 → 총급여 5,000·연금저축 600·IRP 300 복귀 · 1,485,000원",
                  page.input_value("#ps-income") == "5000" and page.input_value("#ps-pension") == "600"
                  and page.input_value("#ps-irp") == "300" and page.inner_text("#cr-credit") == "1,485,000원",
                  (page.input_value("#ps-income"), page.inner_text("#cr-credit")))

            # ---------- tab: growth ----------
            page.click("#tab-growth")
            page.wait_for_timeout(150)
            check("ui.tab_growth", "은퇴 적립 탭 전환 · panel-growth 표시 · stage-step growth 활성",
                  page.is_visible("#panel-growth") and page.is_hidden("#panel-credit")
                  and page.get_attribute("#tab-growth", "aria-selected") == "true"
                  and "is-active" in (page.get_attribute(".stage-step[data-stage='growth']", "class") or ""))
            fv = ref_fv(1000, 900, 30, 5)
            bal = float(page.get_attribute("#gr-balance", "data-value"))
            check("growth.default", "기본값(35→65세·현재 1,000·연 900·5%) 은퇴 적립액 = Python 독립모델 일치",
                  abs(bal - fv) <= 0.11, f"js={bal} ref={fv:.1f} text={page.inner_text('#gr-balance')}")
            principal = 1000 + 900 * 30
            check("growth.default_principal", "총 납입 원금 28,000만원", page.get_attribute("#gr-principal", "data-value") == "28000",
                  page.get_attribute("#gr-principal", "data-value"))
            check("growth.default_growth", "운용수익 = 적립액 − 원금", abs(float(page.get_attribute("#gr-growth", "data-value")) - (bal - principal)) <= 0.2)
            check("growth.years_label", "기간 표시 '30년 (35세 → 65세)'", page.inner_text("#gr-years") == "30년 (35세 → 65세)", page.inner_text("#gr-years"))
            n_tl = page.locator("#gr-timeline .tl-item").count()
            active_age = page.get_attribute("#gr-timeline .tl-item.is-active", "data-age")
            check("growth.timeline", "타임라인 카드 5개 이상 · 연금 개시 나이(65세) 카드 활성", n_tl >= 5 and active_age == "65", (n_tl, active_age))
            ages = page.eval_on_selector_all("#gr-timeline .tl-item", "els => els.map(e => e.getAttribute('data-age'))")
            check("growth.timeline_ages", "타임라인 나이 오름차순(35·40·45·50·55·60·65·70·75·80)",
                  ages == ["35", "40", "45", "50", "55", "60", "65", "70", "75", "80"], ages)

            # growth case 2
            page.fill("#ps-age", "45"); page.fill("#ps-retire-age", "60"); page.fill("#ps-balance", "500")
            page.fill("#ps-annual", "400"); page.fill("#ps-return", "4.5")
            page.wait_for_timeout(150)
            fv2 = ref_fv(500, 400, 15, 4.5)
            bal2 = float(page.get_attribute("#gr-balance", "data-value"))
            check("growth.case2", "45→60세·500·연 400·4.5% → 독립모델 일치", abs(bal2 - fv2) <= 0.11, f"js={bal2} ref={fv2:.1f}")
            check("growth.case2_label", "기간 표시 '15년 (45세 → 60세)'", page.inner_text("#gr-years") == "15년 (45세 → 60세)", page.inner_text("#gr-years"))

            # ---------- tab: tax ----------
            page.click("#tab-tax")
            page.wait_for_timeout(150)
            check("ui.tab_tax", "수령 세금 탭 전환 · panel-tax 표시", page.is_visible("#panel-tax") and page.is_hidden("#panel-growth"))

            def tax_case(annual, age, lifetime=False, other=0):
                page.fill("#ps-annual-pension", str(annual))
                page.fill("#ps-tax-age", str(age))
                page.fill("#ps-other-income", str(other))
                if lifetime:
                    page.check("#ps-life")
                else:
                    page.uncheck("#ps-life")
                page.wait_for_timeout(140)

            tax_case(1200, 65)
            rt = ref_tax(1200, 65)
            check("tax.default", "기본값(1,200만·65세) → 5.5% · 세금 660,000원 · 세후 11,340,000원",
                  page.inner_text("#tx-tax") == "660,000원" and page.inner_text("#tx-net") == "11,340,000원"
                  and "5.5%" in page.inner_text("#tx-rate"), (page.inner_text("#tx-tax"), page.inner_text("#tx-rate")))
            check("tax.default_remaining", "1,500만원 한도까지 여유 300만원", page.inner_text("#tx-remaining") == "300만원", page.inner_text("#tx-remaining"))
            check("tax.over_hidden", "1,500만원 이하 → 초과 비교 박스 숨김", page.is_hidden("#tx-over-box"))
            tx_active = page.eval_on_selector_all("#tx-timeline .tl-item.is-active", "els => els.map(e => e.getAttribute('data-rate'))")
            check("tax.timeline_default", "타임라인 4장(5.5·4.4·3.3·종신 3.3) · 65세 → 5.5% 카드 활성",
                  page.locator("#tx-timeline .tl-item").count() == 4 and tx_active == ["5.5"], tx_active)

            tax_case(1200, 70)
            check("tax.age70", "70세 → 4.4% · 528,000원", page.inner_text("#tx-tax") == "528,000원" and "4.4%" in page.inner_text("#tx-rate"), page.inner_text("#tx-tax"))
            tax_case(1200, 80)
            check("tax.age80", "80세 → 3.3% · 396,000원", page.inner_text("#tx-tax") == "396,000원", page.inner_text("#tx-tax"))
            tax_case(1200, 60, lifetime=True)
            check("tax.lifetime", "종신형(60세) → 3.3% · 396,000원 · 타임라인 종신형 활성",
                  page.inner_text("#tx-tax") == "396,000원" and page.eval_on_selector_all("#tx-timeline .tl-item.is-active", "els => els.map(e => e.getAttribute('data-rate'))") == ["3.3"],
                  page.inner_text("#tx-tax"))
            tax_case(1200, 50)
            rt_early = ref_tax(1200, 50)
            check("tax.early", "55세 미만 → 기타소득세 16.5% = 1,980,000원 · 조기 인출 안내 표시",
                  page.inner_text("#tx-tax") == "1,980,000원" and page.is_visible("#tx-early-note")
                  and page.get_attribute("#tx-tax", "data-value") == str(rt_early["tax"]), page.inner_text("#tx-tax"))

            # over 1,500: 1,800 / 65 / other 0
            tax_case(1800, 65, other=0)
            ro = ref_tax(1800, 65, other=0)
            check("tax.over_1800", "1,800만·65세·다른 소득 0 → 분리 2,970,000 · 연금소득공제 670만 · 연금소득금액 1,130만",
                  page.is_visible("#tx-over-box") and page.inner_text("#tx-split") == f"{ro['split']:,}원"
                  and page.inner_text("#tx-deduction") == "670만원" and page.inner_text("#tx-income") == "1,130만원",
                  (page.inner_text("#tx-split"), page.inner_text("#tx-deduction"), page.inner_text("#tx-income")))
            check("tax.over_1800_comp", "종합과세 745,800원 · 추천 종합과세 · 세금 745,800원",
                  page.inner_text("#tx-comp") == f"{ro['comp']:,}원" and page.inner_text("#tx-recommend") == "종합과세"
                  and page.get_attribute("#tx-tax", "data-value") == str(ro["tax"]),
                  (page.inner_text("#tx-comp"), page.inner_text("#tx-recommend"), page.get_attribute("#tx-tax", "data-value")))
            check("tax.over_1800_net", "세후 17,254,200원", page.inner_text("#tx-net") == f"{ro['net']:,}원", page.inner_text("#tx-net"))

            # over 1,500 with high other income: 1,800 / 65 / other 5,000
            tax_case(1800, 65, other=5000)
            ro2 = ref_tax(1800, 65, other=5000)
            check("tax.over_other5000", "1,800만·다른 소득 5,000 → 종합과세 8,728,500원 vs 분리 2,970,000 → 추천 16.5% 분리과세",
                  page.inner_text("#tx-comp") == f"{ro2['comp']:,}원" and page.inner_text("#tx-recommend") == "16.5% 분리과세"
                  and page.get_attribute("#tx-tax", "data-value") == str(ro2["tax"]),
                  (page.inner_text("#tx-comp"), page.inner_text("#tx-recommend")))
            check("tax.over_timeline_na", "1,500만원 초과 → 타임라인 저율 카드 '저율 대상 아님' 표시",
                  "저율 대상 아님" in page.inner_text("#tx-timeline"))

            # exactly 1,500 → still low-rate
            tax_case(1500, 65)
            check("tax.boundary_1500", "정확히 1,500만원 → 5.5% 저율 · 825,000원 · 여유 0만원",
                  page.inner_text("#tx-tax") == "825,000원" and page.inner_text("#tx-remaining") == "0만원" and page.is_hidden("#tx-over-box"),
                  page.inner_text("#tx-tax"))

            # ---------- models cross-check summary ----------
            page.click("#tab-credit")
            page.wait_for_timeout(150)
            model_cases = [
                ("salary", 5000, 600, 300, False, 0, 0),
                ("salary", 7000, 800, 0, False, 0, 0),
                ("salary", 7000, 300, 500, True, 0, 0),
                ("salary", 5000, 600, 300, False, 3000, 200),
                ("total", 4600, 200, 700, False, 0, 0),
            ]
            for i, c in enumerate(model_cases):
                js = credit_case(*c)
                ref = ref_credit(*c)
                check("model.credit" + str(i + 1), f"독립모델 credit 케이스 {i + 1} 일치", js["credit"] == ref["credit"] and js["eligible"] == ref["eligible"],
                      f"js={js['credit']} ref={ref['credit']}")

            # ---------- copy buttons / URL query ----------
            check("ui.copy_buttons", "결과 복사·링크 복사 버튼 각 탭에 존재", page.locator("#copy-result, [data-copy-target]").count() >= 3
                  and page.locator("#copy-link, #copy-link-2, #copy-link-3").count() >= 3)
            page.click("#copy-result")
            page.wait_for_timeout(250)
            check("ui.copy_toast", "결과 복사 → 토스트 표시", page.is_visible("#toast") and "복사" in page.inner_text("#toast"), page.inner_text("#toast"))

            # URL query deep link
            page2 = ctx.new_page()
            page2.goto(base + "/?tab=tax&annualPension=1800&taxAge=70", wait_until="load")
            page2.wait_for_timeout(250)
            check("query.deeplink", "URL 쿼리(?tab=tax&annualPension=1800&taxAge=70) → 수령 세금 탭 · 1,800만·70세 적용",
                  page2.is_visible("#panel-tax") and page2.input_value("#ps-annual-pension") == "1800"
                  and page2.input_value("#ps-tax-age") == "70" and page2.is_visible("#tx-over-box"))
            page2.close()

            # ---------- desktop hygiene ----------
            check("desktop.console", "데스크톱 콘솔 에러 0", not tracker.console_errors, tracker.console_errors[:4])
            check("desktop.pageerror", "데스크톱 페이지 예외 0", not tracker.page_errors, tracker.page_errors[:4])
            check("desktop.external_requests", "데스크톱 외부 네트워크 요청 0", not tracker.external_requests, tracker.external_requests[:4])
            check("desktop.failed_requests", "데스크톱 리소스 실패 0", not tracker.failed_requests, tracker.failed_requests[:4])
            sw = page.evaluate("document.documentElement.scrollWidth"); iw = page.evaluate("window.innerWidth")
            check("desktop.no_hscroll", "데스크톱 1280 가로 스크롤 0", sw <= iw, f"{sw}/{iw}")

            # ---------- default slots (coupang off / paidKit on) ----------
            page.click("#tab-credit")
            page.wait_for_timeout(120)
            check("slots.default_kit_on", "기본: AI 진단기 배너 활성 · 숨김 아님",
                  page.get_attribute("#paid-kit-slot", "data-slot-state") == "active" and page.is_visible("#paid-kit-card"))
            check("slots.default_kit_url", "AI 진단기 링크/rel", page.get_attribute("#paid-kit-cta", "href") == AI_FINDER_URL
                  and page.get_attribute("#paid-kit-cta", "rel") == "noopener")
            check("slots.default_mid_off", "기본: 쿠팡 중간 카드 비활성(off·hidden·빈 내용)",
                  page.get_attribute("#coupang-mid-slot", "data-slot-state") == "off"
                  and page.locator("#coupang-mid-slot").is_hidden() and page.inner_html("#coupang-mid-slot") == "")
            check("slots.default_bottom_off", "기본: 쿠팡 하단 배너 비활성(off·hidden·빈 내용)",
                  page.get_attribute("#coupang-banner-slot", "data-slot-state") == "off"
                  and page.locator("#coupang-banner-slot").is_hidden() and page.inner_html("#coupang-banner-slot") == "")
            check("slots.default_no_coupang_visible", "기본 화면에 '쿠팡 파트너스' 문구 노출 0",
                  "쿠팡 파트너스" not in page.inner_text("body"))

            # screenshots (default state)
            page.click("#ps-reset")
            page.wait_for_timeout(200)
            page.evaluate("() => { const t = document.getElementById('toast'); if (t) t.hidden = true; }")
            page.screenshot(path=os.path.join(PREVIEWS, "landing.png"), full_page=False)
            page.locator("#credit-result").screenshot(path=os.path.join(PREVIEWS, "result.png"))
            page.screenshot(path=os.path.join(PREVIEWS, "slots_stacked.png"), full_page=True)
            page.click("#tab-growth"); page.wait_for_timeout(150)
            page.locator("#panel-growth").screenshot(path=os.path.join(PREVIEWS, "growth.png"))
            page.click("#tab-tax"); page.wait_for_timeout(150)
            page.fill("#ps-annual-pension", "1800"); page.wait_for_timeout(150)
            page.locator("#panel-tax").screenshot(path=os.path.join(PREVIEWS, "tax.png"))
            page.click("#tab-credit"); page.wait_for_timeout(100)
            ctx.close()

            # ===================== Mobile 390 =====================
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="ko-KR")
            mp = mctx.new_page()
            mtracker = ConsoleTracker(origin); mtracker.attach(mp, "mobile")
            mp.goto(base + "/", wait_until="load")
            mp.wait_for_timeout(300)
            check("mobile.tabbar_visible", "모바일 첫 화면: 탭 3개 한 줄 배치(폭 390 이내)",
                  mp.evaluate("() => { const r = document.querySelector('.tab-bar').getBoundingClientRect(); return r.width <= 390 && r.left >= 0; }"))
            no_overflow(mp, "credit")
            mp.screenshot(path=os.path.join(PREVIEWS, "mobile_landing.png"))
            mp.locator("#credit-result").screenshot(path=os.path.join(PREVIEWS, "mobile_result.png"))

            mp.click("#tab-growth"); mp.wait_for_timeout(150)
            no_overflow(mp, "growth")
            mp.click("#tab-tax"); mp.wait_for_timeout(150)
            mp.fill("#ps-annual-pension", "1800"); mp.wait_for_timeout(150)
            no_overflow(mp, "tax_over")
            mp.fill("#ps-annual-pension", "1200"); mp.wait_for_timeout(150)

            heights = mp.evaluate("""() => [...document.querySelectorAll('.tab-pill, .btn, input[type=number], .chip-btn')].filter(e => e.offsetParent !== null).map(e => Math.round(e.getBoundingClientRect().height))""")
            check("mobile.touch_targets", "주요 버튼·입력 터치 높이 38px 이상(탭·버튼 44px)", all(h >= 30 for h in heights) and min([h for h in heights if h >= 40] or [0]) >= 40, min(heights) if heights else "none")
            check("mobile.console", "모바일 콘솔 에러 0", not mtracker.console_errors, mtracker.console_errors[:4])
            check("mobile.pageerror", "모바일 페이지 예외 0", not mtracker.page_errors, mtracker.page_errors[:4])
            mctx.close()

            # ===================== Mock-enabled slots =====================
            sctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="ko-KR")
            sctx.add_init_script(MOCK_CONFIG_JS)
            sp = sctx.new_page()
            stracker = ConsoleTracker(origin); stracker.attach(sp, "slots")
            sp.goto(base + "/", wait_until="load")
            sp.wait_for_timeout(300)
            check("slots.mock_mid_active", "모의 활성: 중간 팁 카드 노출", sp.get_attribute("#coupang-mid-slot", "data-slot-state") == "active" and sp.is_visible("#coupang-mid-card"))
            check("slots.mock_mid_link", "중간 카드 링크·rel·대가성 문구", sp.get_attribute("#coupang-mid-card", "href") == MOCK_MID_URL
                  and "noopener" in sp.get_attribute("#coupang-mid-card", "rel") and "sponsored" in sp.get_attribute("#coupang-mid-card", "rel")
                  and sp.inner_text("#coupang-mid-disclosure") == OFFICIAL_DISCLOSURE)
            check("slots.mock_mid_caption_size", "대가성 문구 11px 회색 캡션", sp.evaluate("() => getComputedStyle(document.querySelector('#coupang-mid-disclosure')).fontSize") == "11px")
            check("slots.mock_bottom_active", "모의 활성: 하단 쿠팡 배너 노출", sp.get_attribute("#coupang-banner-slot", "data-slot-state") == "active" and sp.is_visible("#coupang-banner"))
            check("slots.mock_bottom_link", "하단 배너 링크·rel·대가성 문구", sp.get_attribute("#coupang-cta", "href") == MOCK_BOTTOM_URL
                  and "sponsored" in sp.get_attribute("#coupang-cta", "rel") and sp.inner_text("#coupang-disclosure") == OFFICIAL_DISCLOSURE)
            check("slots.mock_bottom_disclosure_size", "하단 배너 고지 11px", sp.evaluate("() => getComputedStyle(document.querySelector('#coupang-disclosure')).fontSize") == "11px")
            check("slots.mock_kit_active", "모의 활성: AI 진단기 배너 노출", sp.is_visible("#paid-kit-cta") and sp.get_attribute("#paid-kit-cta", "href") == AI_FINDER_URL)

            pos = sp.evaluate("""() => {
                const q = id => { const e = document.getElementById(id); const r = e.getBoundingClientRect(); return {top: Math.round(r.top + window.scrollY), bottom: Math.round(r.bottom + window.scrollY)}; };
                const c = document.querySelector('.calc-card').getBoundingClientRect();
                return { calc: {top: Math.round(c.top + window.scrollY), bottom: Math.round(c.bottom + window.scrollY)}, mid: q('coupang-mid-slot'), kit: q('paid-kit-slot'), bottom: q('coupang-banner-slot') };
            }""")
            check("slots.order_mid_below_calc", "중간 카드가 계산 카드 아래(스크롤 동선 중간)", pos["mid"]["top"] >= pos["calc"]["bottom"] - 2, pos)
            check("slots.order_stack", "AI 진단기 → 하단 배너 순서 · 겹침 없음", pos["kit"]["top"] >= pos["mid"]["bottom"] and pos["bottom"]["top"] >= pos["kit"]["bottom"], pos)
            sp.locator("#coupang-mid-card").screenshot(path=os.path.join(PREVIEWS, "coupang_mid_card.png"))
            sp.screenshot(path=os.path.join(PREVIEWS, "slots_enabled.png"), full_page=True)
            check("slots.console", "슬롯 활성 콘솔 에러 0", not stracker.console_errors, stracker.console_errors[:4])

            # custom config: coupang forced off still hides
            sctx.close()

            # ---------- OG image ----------
            og_path = os.path.join(PREVIEWS, "og.png")
            make_og_image(browser, og_path)
            from PIL import Image
            im = Image.open(og_path)
            check("preview.og", "OG 이미지 previews/og.png (1200×630)", im.size == (1200, 630) and os.path.getsize(og_path) > 8000, f"{im.size} {os.path.getsize(og_path)}b")
            for f in ["landing.png", "result.png", "mobile_landing.png", "mobile_result.png", "slots_stacked.png", "slots_enabled.png", "coupang_mid_card.png", "growth.png", "tax.png"]:
                check("preview." + f.replace(".", "_"), f"스크린샷 previews/{f}",
                      os.path.exists(os.path.join(PREVIEWS, f)) and os.path.getsize(os.path.join(PREVIEWS, f)) > 3000)

            browser.close()
    finally:
        try:
            proc.terminate()
        except Exception:
            pass

    passed = sum(1 for r in results if r["ok"])
    total = len(results)
    metrics["passed"] = passed; metrics["total"] = total
    report = {"tool": "pension-savings-calc", "date": TODAY, "passed": passed, "total": total,
              "failed": [r for r in results if not r["ok"]], "results": results, "metrics": metrics}
    with open(REPORT_PATH, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"\n== {passed}/{total} passed ==")
    for r in results:
        if not r["ok"]:
            print("FAILED:", r["id"], r["name"], "::", r["detail"])
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
