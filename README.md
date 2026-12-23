# 연금나침반 — 2027 연금저축·IRP 세액공제 & 은퇴 적립액 계산기

무료 웹툴. GitHub Pages `koreansumilim/pension-savings-calc` → https://koreansumilim.github.io/pension-savings-calc/

## 구성

- `index.html` — 필 탭 3종(세액공제 / 은퇴 적립 / 수령 세금) + 타임라인 카드 레이아웃. `<head>`에 `google-site-verification`, OG/Twitter, JSON-LD(FAQPage 10문항 + WebApplication).
- `styles.css` — 소프트스카이·피치·크림 파스텔, 필 탭·타임라인 카드, 모바일 390px 대응.
- `app.js` — `window.PensionCompass` 계산 엔진. 상단 `POLICY`에 2027-01-01 기준 정리.
- `config.js` — `window.PENSION_COMPASS_CONFIG`. `paidKit`(AI 부수익 진단기, enabled:true), `coupangMidBanner`·`coupangBanner`(기본 enabled:false, url:'').
- `tests/verify.py` — 로컬 Playwright 검증(108항목) → `tests/report.json`.
- `previews/` — og.png(1200×630) 및 스크린샷.
- `robots.txt`, `sitemap.xml`(lastmod 2026-12-24), `.nojekyll`.

## 기준 (확인일 2026-12-24 · 2027-01-01 시행)

- 연금저축 600만원 / 연금저축+IRP(퇴직연금) 합산 900만원 (소득세법 제59조의3)
- 총급여 5,500만원 이하(종합소득 4,500만원 이하) 15% → 지방소득세 포함 16.5% / 초과 12% → 13.2%
- 최대 환급 148만 5천원 / 118만 8천원
- 2027 신설(법률 제22151호, 2026-12-22 공포): 청년(시행령 예정) 퇴직연금계좌 납입분 15%(지방세 포함 16.5%)
- ISA 만기 전환금 추가한도: 전환금액 10%, 최대 300만원(2027부터 직전 2개 과세기간 적용액 차감·생산적금융 ISA 포함)
- 연금소득세: 55~69세 5.5% · 70~79세 4.4% · 80세 이상 3.3% · 종신형 3.3%
- 연 1,500만원 이하 저율 분리과세 / 초과 시 전액 16.5% 분리과세 또는 종합과세 (연금소득공제 제47조의2 별도)
- 55세 전 연금외수령: 기타소득세 16.5%

## 배너

| 슬롯 | 상태 | 위치 |
| --- | --- | --- |
| `paidKit` (AI 부수익 1분 진단기) | `enabled: true` | 하단 `#paid-kit-slot` |
| `coupangMidBanner` | `enabled: false`, `url: ''` | 계산 카드 바로 아래 `#coupang-mid-slot` (에디터 추천 팁 카드, 대가성 문구 11px 회색) |
| `coupangBanner` | `enabled: false`, `url: ''` | 하단 `#coupang-banner-slot` |

쿠팡 파트너스 웹사이트 등록·단축 링크 발급은 05:30 이후 별도 진행 후 `config.js`의 `url`과 `enabled`를 바꿔 재배포합니다.

## 검증

```bash
python3 tests/verify.py   # 108/108
```
