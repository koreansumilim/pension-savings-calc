/* ==========================================================================
   연금나침반 — 2027 연금저축·IRP 세액공제 & 은퇴 적립액 계산기
   순수 브라우저 계산 · 외부 요청 없음 · 입력값은 URL 쿼리로만 공유
   ========================================================================== */
(function () {
  'use strict';

  var CFG = window.PENSION_COMPASS_CONFIG || {};

  /* 기준: 2027-01-01 시행 (소득세법 — 2026-12-22 공포 법률 제22151호 반영, 2026-12-24 확인) */
  var POLICY = {
    asOf: '2027-01-01',
    verified: '2026-12-24',
    /* 연금계좌 세액공제 (소득세법 제59조의3) — 금액 단위: 만원 */
    pensionLimit: 600,          /* 연금저축계좌 공제 대상 한도 */
    combinedLimit: 900,         /* 연금저축 + 퇴직연금(IRP·DC 추가납입) 합산 한도 */
    lowIncomeSalary: 5500,      /* 근로소득만: 총급여 5,500만원 이하 → 15% (+지방세 10% = 16.5%) */
    lowIncomeTotal: 4500,       /* 종합소득: 종합소득금액 4,500만원 이하 → 15% */
    rateLow: 16.5,              /* 지방소득세 포함 */
    rateHigh: 13.2,             /* 지방소득세 포함 */
    youthRate: 16.5,            /* 2027-01-01 신설: 청년(시행령 예정) 퇴직연금계좌 납입 15% (+지방세) */
    isaRatePct: 10,             /* ISA 만기 전환금 추가한도: 전환금액의 10% */
    isaCap: 300,                /* 추가한도 상한 (기본 900만원과 별도 → 최대 1,200만원) */
    /* 연금 수령 (소득세법 제129조·제14조·제64조의4·제47조의2) */
    taxFreeLimit: 1500,         /* 연 1,500만원 이하 저율 분리과세 */
    splitRate: 16.5,            /* 1,500만원 초과 시 선택 가능한 분리과세(15% + 지방세) */
    lifetimeRate: 3.3,          /* 종신형(2026-01-01부터 3.3%) */
    earlyWithdrawRate: 16.5,    /* 55세 전 연금외수령 기타소득세(15% + 지방세) */
    pensionTaxRates: [          /* 확정기간형 연금소득세 (지방소득세 포함) */
      { minAge: 55, maxAge: 69, rate: 5.5, label: '55~69세' },
      { minAge: 70, maxAge: 79, rate: 4.4, label: '70~79세' },
      { minAge: 80, maxAge: 200, rate: 3.3, label: '80세 이상' }
    ],
    deductionMax: 900,          /* 연금소득공제 한도 (제47조의2) */
    /* 종합소득세 기본세율 [과세표준 상한(만원), 세율, 누진공제(만원)] */
    incomeTaxBrackets: [
      [1400, 0.06, 0],
      [5000, 0.15, 126],
      [8800, 0.24, 576],
      [15000, 0.35, 1544],
      [30000, 0.38, 1994],
      [50000, 0.40, 2594],
      [100000, 0.42, 3594],
      [Infinity, 0.45, 6594]
    ],
    localTaxRate: 0.10          /* 지방소득세 = 소득세의 10% */
  };

  /* ---------- 숫자·표시 도우미 ---------- */
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function num(v, fallback) {
    var n = parseFloat(String(v).replace(/,/g, ''));
    return isFinite(n) ? n : (fallback || 0);
  }
  function clampNum(v, min, max, fallback) {
    var n = num(v, fallback);
    if (!isFinite(n)) n = fallback;
    return Math.min(max, Math.max(min, n));
  }
  function roundWon(n) { return Math.round(n); }
  function fmtWon(n) {
    var v = Math.round(n);
    return String(v).replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '원';
  }
  function fmtMan(man) {
    var v = Math.round(man * 10) / 10;
    if (Math.abs(v) >= 10000) {
      var eok = Math.floor(v / 10000);
      var rest = Math.round((v - eok * 10000) * 10) / 10;
      return eok.toLocaleString('ko-KR') + '억' + (rest > 0 ? ' ' + rest.toLocaleString('ko-KR') + '만원' : '원');
    }
    return v.toLocaleString('ko-KR') + '만원';
  }
  function fmtPct(v) {
    var r = Math.round(v * 10) / 10;
    return (Math.abs(r - Math.round(r)) < 1e-9 ? String(Math.round(r)) : r.toFixed(1)) + '%';
  }
  function fmtNumber(n) { return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }

  /* ---------- ① 세액공제 계산 ---------- */
  function calcCredit(inp) {
    var incomeType = inp.incomeType === 'total' ? 'total' : 'salary';
    var income = Math.max(0, num(inp.income, 0));
    var pension = Math.max(0, num(inp.pension, 0));
    var irp = Math.max(0, num(inp.irp, 0));
    var isa = Math.max(0, num(inp.isa, 0));
    var isaPrior = Math.max(0, num(inp.isaPrior, 0));
    var youth = !!inp.youth;

    var lowBracket = incomeType === 'salary'
      ? income <= POLICY.lowIncomeSalary
      : income <= POLICY.lowIncomeTotal;
    var baseRate = lowBracket ? POLICY.rateLow : POLICY.rateHigh;

    var pensionEligible = Math.min(pension, POLICY.pensionLimit);
    var irpEligible = Math.min(irp, Math.max(0, POLICY.combinedLimit - pensionEligible));
    var basicEligible = pensionEligible + irpEligible;

    /* ISA 만기 전환 추가한도: 전환금액의 10% · 상한 300만원 (직전 2개 과세기간 적용액 차감) */
    var isaAdditional = 0;
    if (isa > 0) {
      var room = Math.max(0, POLICY.isaCap - isaPrior);
      isaAdditional = Math.min(Math.floor(isa * POLICY.isaRatePct / 100), room);
    }

    /* 청년 퇴직연금 특례: 소득 기준 초과(13.2%) 구간에서도 퇴직연금 납입분은 15%+지방세 = 16.5% */
    var youthApplied = youth && !lowBracket && irpEligible > 0;
    var irpRate = youthApplied ? POLICY.youthRate : baseRate;

    var creditPension = roundWon(pensionEligible * 10000 * baseRate / 100);
    var creditIRP = roundWon(irpEligible * 10000 * irpRate / 100);
    var creditISA = roundWon(isaAdditional * 10000 * baseRate / 100);
    var totalCredit = creditPension + creditIRP + creditISA;
    var totalEligible = basicEligible + isaAdditional;
    var remainingBasic = Math.max(0, POLICY.combinedLimit - basicEligible);
    var extraCreditIfFilled = roundWon(remainingBasic * 10000 * baseRate / 100);
    var maxCredit = roundWon((POLICY.combinedLimit * 10000 * baseRate / 100) + (POLICY.isaCap * 10000 * baseRate / 100));
    var effectiveRate = totalEligible > 0 ? (totalCredit / (totalEligible * 10000) * 100) : baseRate;

    return {
      incomeType: incomeType,
      income: income,
      lowBracket: lowBracket,
      baseRate: baseRate,
      pensionEligible: pensionEligible,
      irpEligible: irpEligible,
      basicEligible: basicEligible,
      isaAdditional: isaAdditional,
      youthApplied: youthApplied,
      irpRate: irpRate,
      creditPension: creditPension,
      creditIRP: creditIRP,
      creditISA: creditISA,
      totalCredit: totalCredit,
      totalEligible: totalEligible,
      remainingBasic: remainingBasic,
      extraCreditIfFilled: extraCreditIfFilled,
      maxCredit: maxCredit,
      effectiveRate: effectiveRate,
      overPensionLimit: Math.max(0, pension - pensionEligible),
      overCombinedLimit: Math.max(0, (pension + irp) - basicEligible)
    };
  }

  /* ---------- ② 은퇴 적립액 계산 ---------- */
  function futureValueMan(startMan, annualMan, years, annualReturnPct) {
    var n = Math.max(0, Math.round(years * 12));
    var r = Math.max(0, annualReturnPct) / 100;
    var i = r > 0 ? Math.pow(1 + r, 1 / 12) - 1 : 0;
    var startWon = startMan * 10000;
    var monthly = annualMan * 10000 / 12;
    var fv;
    if (i === 0) {
      fv = startWon + monthly * n;
    } else {
      var f = Math.pow(1 + i, n);
      fv = startWon * f + monthly * (f - 1) / i;
    }
    return fv / 10000; /* 만원 */
  }

  function calcGrowth(inp) {
    var age = Math.round(clampNum(inp.age, 19, 90, 35));
    var retireAge = Math.round(clampNum(inp.retireAge, Math.min(91, age + 1), 95, 65));
    var balance = Math.max(0, num(inp.balance, 0));
    var annual = Math.max(0, num(inp.annual, 0));
    var ret = clampNum(inp.ret, 0, 20, 5);
    var years = retireAge - age;
    var fv = futureValueMan(balance, annual, years, ret);
    var principal = balance + annual * years;
    var growth = fv - principal;

    /* 타임라인 마일스톤: 현재 나이 → 5년 단위 → 55·60·65·70·75·80세 */
    var ages = {};
    ages[age] = true;
    ages[retireAge] = true;
    [40, 45, 50, 55, 60, 65, 70, 75, 80].forEach(function (a) {
      if (a >= age && a <= 80) ages[a] = true;
    });
    var list = Object.keys(ages).map(Number).filter(function (a) { return a >= age && a <= 85; }).sort(function (a, b) { return a - b; });
    var milestones = list.map(function (a) {
      var y = a - age;
      var bal = futureValueMan(balance, annual, y, ret);
      return {
        age: a,
        years: y,
        balance: Math.round(bal * 10) / 10,
        contributed: Math.round((balance + annual * y) * 10) / 10,
        isRetire: a === retireAge
      };
    });

    return {
      age: age,
      retireAge: retireAge,
      years: years,
      fv: Math.round(fv * 10) / 10,
      principal: Math.round(principal * 10) / 10,
      growth: Math.round(growth * 10) / 10,
      ret: ret,
      annual: annual,
      balance: balance,
      milestones: milestones
    };
  }

  /* ---------- ③ 연금 수령 세금 계산 ---------- */
  function pensionIncomeDeduction(annualMan) {
    var d;
    if (annualMan <= 350) d = annualMan;
    else if (annualMan <= 700) d = 350 + (annualMan - 350) * 0.4;
    else if (annualMan <= 1400) d = 490 + (annualMan - 700) * 0.2;
    else d = 630 + (annualMan - 1400) * 0.1;
    return Math.min(POLICY.deductionMax, d);
  }

  function incomeTaxWon(taxBaseMan) {
    var base = Math.max(0, taxBaseMan);
    var bracket = POLICY.incomeTaxBrackets[POLICY.incomeTaxBrackets.length - 1];
    for (var k = 0; k < POLICY.incomeTaxBrackets.length; k++) {
      if (base <= POLICY.incomeTaxBrackets[k][0]) { bracket = POLICY.incomeTaxBrackets[k]; break; }
    }
    var taxMan = Math.max(0, base * bracket[1] - bracket[2]);
    var taxWon = taxMan * 10000;
    return taxWon * (1 + POLICY.localTaxRate); /* 지방소득세 포함 */
  }

  function lowRateForAge(age) {
    if (age < 55) return null;
    if (age < 70) return 5.5;
    if (age < 80) return 4.4;
    return 3.3;
  }

  function calcPensionTax(inp) {
    var annual = Math.max(0, num(inp.annual, 0)); /* 만원 */
    var age = Math.round(clampNum(inp.age, 19, 110, 65));
    var lifetime = !!inp.lifetime;
    var otherIncome = Math.max(0, num(inp.otherIncome, 0)); /* 만원, 연금소득금액 제외 */
    var annualWon = annual * 10000;

    var out = {
      annual: annual,
      annualWon: annualWon,
      age: age,
      lifetime: lifetime,
      otherIncome: otherIncome,
      over: annual > POLICY.taxFreeLimit,
      early: age < 55,
      remainingToLimit: Math.max(0, POLICY.taxFreeLimit - annual)
    };

    if (age < 55) {
      var earlyTax = roundWon(annualWon * POLICY.earlyWithdrawRate / 100);
      out.rate = POLICY.earlyWithdrawRate;
      out.tax = earlyTax;
      out.net = annualWon - earlyTax;
      out.rateLabel = '55세 전 연금외수령 · 기타소득세 16.5%';
      return out;
    }

    if (!out.over) {
      var rate = lifetime ? POLICY.lifetimeRate : lowRateForAge(age);
      out.rate = rate;
      out.rateLabel = lifetime ? '종신형 연금 · 3.3%' : ('연금소득세 ' + fmtPct(rate) + ' (지방소득세 포함)');
      out.tax = roundWon(annualWon * rate / 100);
      out.net = annualWon - out.tax;
      out.pensionDeduction = 0;
      out.pensionIncome = annual;
      return out;
    }

    /* 1,500만원 초과: 전액 16.5% 분리과세 vs 전액 종합과세 */
    var splitTax = roundWon(annualWon * POLICY.splitRate / 100);
    var deduction = pensionIncomeDeduction(annual);
    var pensionIncome = Math.max(0, annual - deduction);
    var compTax = roundWon(incomeTaxWon(otherIncome + pensionIncome));
    out.rate = POLICY.splitRate;
    out.rateLabel = '1,500만원 초과 · 전액 16.5% 분리과세 또는 종합과세';
    out.splitTax = splitTax;
    out.compTax = compTax;
    out.pensionDeduction = Math.round(deduction * 10) / 10;
    out.pensionIncome = Math.round(pensionIncome * 10) / 10;
    out.recommended = compTax < splitTax ? 'comp' : 'split';
    out.tax = Math.min(splitTax, compTax);
    out.net = annualWon - out.tax;
    return out;
  }

  /* ---------- 화면 렌더 ---------- */
  function setText(sel, text) { var el = $(sel); if (el) el.textContent = text; }
  function setData(sel, value) { var el = $(sel); if (el) el.setAttribute('data-value', String(value)); }

  function renderCredit() {
    var incomeTypeEl = $('input[name="ps-income-type"]:checked');
    var res = calcCredit({
      incomeType: incomeTypeEl ? incomeTypeEl.value : 'salary',
      income: num($('#ps-income').value, 0),
      pension: num($('#ps-pension').value, 0),
      irp: num($('#ps-irp').value, 0),
      youth: $('#ps-youth') ? $('#ps-youth').checked : false,
      isa: num($('#ps-isa').value, 0),
      isaPrior: num($('#ps-isa-prior').value, 0)
    });

    setText('#cr-eligible', fmtMan(res.totalEligible));
    setData('#cr-eligible', res.totalEligible);
    var rateText = res.youthApplied
      ? ('연금저축 ' + fmtPct(res.baseRate) + ' · 청년 퇴직연금 ' + fmtPct(res.irpRate))
      : fmtPct(res.baseRate);
    setText('#cr-rate', rateText);
    setData('#cr-rate', res.baseRate);
    setText('#cr-credit', fmtWon(res.totalCredit));
    setData('#cr-credit', res.totalCredit);
    setText('#cr-remaining', fmtMan(res.remainingBasic));
    setData('#cr-remaining', res.remainingBasic);
    setText('#cr-extra', fmtWon(res.extraCreditIfFilled));
    setData('#cr-extra', res.extraCreditIfFilled);
    setText('#cr-max', fmtWon(res.maxCredit));
    setText('#cr-rate-note', res.lowBracket
      ? (res.incomeType === 'salary' ? '총급여 ' + fmtNumber(res.income) + '만원 ≤ 5,500만원 → 16.5% 구간' : '종합소득금액 ' + fmtNumber(res.income) + '만원 ≤ 4,500만원 → 16.5% 구간')
      : (res.incomeType === 'salary' ? '총급여 ' + fmtNumber(res.income) + '만원 > 5,500만원 → 13.2% 구간' : '종합소득금액 ' + fmtNumber(res.income) + '만원 > 4,500만원 → 13.2% 구간'));

    var barPct = Math.min(100, Math.round(res.basicEligible / POLICY.combinedLimit * 1000) / 10);
    var bar = $('#cr-bar'); if (bar) bar.style.width = barPct + '%';
    var barWrap = $('#cr-bar-wrap'); if (barWrap) barWrap.setAttribute('aria-valuenow', String(barPct));

    var noteParts = [];
    if (res.totalEligible === 0) noteParts.push('납입액을 입력하면 세액공제 규모가 바로 계산돼요.');
    else noteParts.push('연금계좌에 ' + fmtMan(res.totalEligible) + '을 공제 대상으로 인정받아 세금 ' + fmtWon(res.totalCredit) + '을 줄이는 계산이에요(지방소득세 포함·결정세액 한도).');
    if (res.remainingBasic > 0) noteParts.push('기본 한도 900만원까지 ' + fmtMan(res.remainingBasic) + '이 남아 있어요. 12월 31일 전에 더 넣으면 최대 ' + fmtWon(res.extraCreditIfFilled) + '을 더 돌려받아요.');
    else noteParts.push('연금저축·IRP 합산 기본 한도 900만원을 모두 채웠어요.');
    if (res.youthApplied) noteParts.push('청년 퇴직연금계좌 납입분(' + fmtMan(res.irpEligible) + ')은 소득 기준과 무관하게 16.5%를 적용했어요.');
    if (res.overPensionLimit > 0) noteParts.push('연금저축 ' + fmtMan(res.overPensionLimit) + '은 600만원 한도를 넘어 세액공제 대상에서 빠졌어요(IRP로 넣으면 합산 900만원까지 인정).');
    if (res.overCombinedLimit > 0) noteParts.push('합산 900만원을 넘는 ' + fmtMan(res.overCombinedLimit) + '은 올해 공제 대상이 아니에요(이월공제 신청 가능).');
    if (res.isaAdditional > 0) noteParts.push('ISA 만기 전환금 추가한도 ' + fmtMan(res.isaAdditional) + '을 더해 ' + fmtWon(res.creditISA) + '을 추가로 공제받아요.');
    setText('#cr-note', noteParts.join(' '));

    setText('#cr-breakdown', '연금저축 ' + fmtMan(res.pensionEligible) + ' × ' + fmtPct(res.baseRate) + ' = ' + fmtWon(res.creditPension)
      + ' · IRP ' + fmtMan(res.irpEligible) + ' × ' + fmtPct(res.irpRate) + ' = ' + fmtWon(res.creditIRP)
      + (res.isaAdditional > 0 ? ' · ISA 추가 ' + fmtMan(res.isaAdditional) + ' × ' + fmtPct(res.baseRate) + ' = ' + fmtWon(res.creditISA) : ''));

    return res;
  }

  function renderGrowth() {
    var res = calcGrowth({
      age: num($('#ps-age').value, 35),
      retireAge: num($('#ps-retire-age').value, 65),
      balance: num($('#ps-balance').value, 0),
      annual: num($('#ps-annual').value, 0),
      ret: num($('#ps-return').value, 5)
    });
    setText('#gr-balance', fmtMan(res.fv) + '원');
    setData('#gr-balance', res.fv);
    setText('#gr-principal', fmtMan(res.principal) + '원');
    setData('#gr-principal', res.principal);
    setText('#gr-growth', fmtMan(res.growth) + '원');
    setData('#gr-growth', res.growth);
    setText('#gr-years', res.years + '년 (' + res.age + '세 → ' + res.retireAge + '세)');
    setText('#gr-return-label', '연 ' + fmtPct(res.ret) + ' 가정');
    setText('#gr-verdict', res.years > 0
      ? (res.age + '세부터 ' + res.retireAge + '세까지 ' + res.years + '년간 매년 ' + fmtMan(res.annual) + '씩 넣으면, 연 ' + fmtPct(res.ret) + ' 수익률 가정 시 약 ' + fmtMan(res.fv) + '이 쌓여요. 그중 운용수익은 ' + fmtMan(res.growth) + '이에요.')
      : '은퇴 나이를 현재 나이보다 크게 입력해 주세요.');

    var tl = $('#gr-timeline');
    if (tl) {
      var html = '';
      res.milestones.forEach(function (m) {
        var active = m.isRetire ? ' is-active' : '';
        html += '<li class="tl-item' + active + '" data-age="' + m.age + '">' +
          '<span class="tl-dot" aria-hidden="true"></span>' +
          '<div class="tl-card">' +
            '<div class="tl-head"><strong class="tl-age">' + m.age + '세</strong>' +
            (m.isRetire ? '<span class="tl-badge">연금 개시</span>' : '<span class="tl-years">+' + m.years + '년</span>') + '</div>' +
            '<span class="tl-balance" data-value="' + m.balance + '">' + fmtMan(m.balance) + '원</span>' +
            '<span class="tl-sub">납입 원금 ' + fmtMan(m.contributed) + ' · 운용수익 ' + fmtMan(m.balance - m.contributed) + '</span>' +
          '</div>' +
        '</li>';
      });
      tl.innerHTML = html;
    }
    return res;
  }

  function renderTax() {
    var res = calcPensionTax({
      annual: num($('#ps-annual-pension').value, 0),
      age: num($('#ps-tax-age').value, 65),
      lifetime: $('#ps-life') ? $('#ps-life').checked : false,
      otherIncome: num($('#ps-other-income').value, 0)
    });
    setText('#tx-tax', fmtWon(res.tax));
    setData('#tx-tax', res.tax);
    setText('#tx-rate', res.rateLabel);
    setData('#tx-rate', res.rate);
    setText('#tx-net', fmtWon(res.net));
    setData('#tx-net', res.net);
    setText('#tx-remaining', fmtMan(res.remainingToLimit));

    var overBox = $('#tx-over-box');
    if (overBox) {
      overBox.hidden = !res.over;
      if (res.over) {
        setText('#tx-split', fmtWon(res.splitTax));
        setText('#tx-comp', fmtWon(res.compTax));
        setText('#tx-deduction', fmtMan(res.pensionDeduction));
        setText('#tx-income', fmtMan(res.pensionIncome));
        setText('#tx-recommend', res.recommended === 'comp' ? '종합과세' : '16.5% 분리과세');
      }
    }
    var earlyBox = $('#tx-early-note');
    if (earlyBox) earlyBox.hidden = !res.early;

    var verdict;
    if (res.early) {
      verdict = '55세 미만 인출은 연금소득세가 아니라 기타소득세 16.5%(지방소득세 포함)가 붙어요. 연금으로 받으려면 만 55세 이후·가입 5년 경과 요건을 확인하세요.';
    } else if (!res.over) {
      verdict = '연 ' + fmtMan(res.annual) + '은 1,500만원 이하라 ' + res.rateLabel + '로 분리과세되고 끝나요. 세후 실수령액은 ' + fmtWon(res.net) + '이에요. 한도까지 ' + fmtMan(res.remainingToLimit) + ' 여유가 있어요.';
    } else {
      verdict = '연 ' + fmtMan(res.annual) + '은 1,500만원을 넘어 전액이 16.5% 분리과세(' + fmtWon(res.splitTax) + ') 또는 종합과세(' + fmtWon(res.compTax) + ') 중 하나로 과세돼요. 이 조건에서는 ' + (res.recommended === 'comp' ? '종합과세' : '16.5% 분리과세') + '가 더 유리해 보여요. 다음 해 5월 신고 때 유리한 쪽을 고르세요.';
    }
    setText('#tx-verdict', verdict);

    /* 타임라인 카드: 나이 구간별 세율 */
    var tl = $('#tx-timeline');
    if (tl) {
      var stages = [
        { key: '55', label: '55~69세', rate: 5.5, active: !res.lifetime && res.age >= 55 && res.age < 70 && !res.early },
        { key: '70', label: '70~79세', rate: 4.4, active: !res.lifetime && res.age >= 70 && res.age < 80 && !res.early },
        { key: '80', label: '80세 이상', rate: 3.3, active: !res.lifetime && res.age >= 80 },
        { key: 'life', label: '종신형', rate: 3.3, active: res.lifetime }
      ];
      var html = '';
      stages.forEach(function (s) {
        var tax, net;
        if (res.early || res.over) {
          tax = null;
        } else {
          tax = roundWon(res.annualWon * s.rate / 100);
          net = res.annualWon - tax;
        }
        html += '<li class="tl-item tl-rate-item' + (s.active ? ' is-active' : '') + '" data-rate="' + s.rate + '">' +
          '<span class="tl-dot" aria-hidden="true"></span>' +
          '<div class="tl-card">' +
            '<div class="tl-head"><strong class="tl-age">' + s.label + '</strong><span class="tl-badge">' + fmtPct(s.rate) + '</span></div>' +
            (tax === null
              ? '<span class="tl-balance tl-na">' + (res.early ? '55세 미만 정상 수령 불가' : '1,500만원 초과로 저율 대상 아님') + '</span>'
              : '<span class="tl-balance" data-value="' + net + '">세후 ' + fmtWon(net) + '</span><span class="tl-sub">세금 ' + fmtWon(tax) + '</span>') +
          '</div>' +
        '</li>';
      });
      tl.innerHTML = html;
    }
    return res;
  }

  /* ---------- 탭 ---------- */
  function setTab(tab) {
    var valid = ['credit', 'growth', 'tax'];
    if (valid.indexOf(tab) === -1) tab = 'credit';
    $all('.tab-pill').forEach(function (btn) {
      var on = btn.getAttribute('data-tab') === tab;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-selected', on ? 'true' : 'false');
      btn.setAttribute('tabindex', on ? '0' : '-1');
    });
    $all('.tab-panel').forEach(function (p) {
      var on = p.getAttribute('data-panel') === tab;
      p.hidden = !on;
    });
    $all('.stage-step').forEach(function (st) {
      st.classList.toggle('is-active', st.getAttribute('data-stage') === tab);
    });
    var active = $('.tab-pill[data-tab="' + tab + '"]');
    if (active) active.focus({ preventScroll: true });
    return tab;
  }

  /* ---------- URL 쿼리 ---------- */
  function setQuery() {
    if (window.history && history.replaceState) {
      var p = new URLSearchParams();
      var tab = $('.tab-pill.is-active'); if (tab) p.set('tab', tab.getAttribute('data-tab'));
      var q = [
        ['incomeType', ($('input[name="ps-income-type"]:checked') || {}).value || 'salary'],
        ['income', $('#ps-income').value], ['pension', $('#ps-pension').value], ['irp', $('#ps-irp').value],
        ['youth', $('#ps-youth').checked ? '1' : '0'],
        ['isa', $('#ps-isa').value], ['isaPrior', $('#ps-isa-prior').value],
        ['age', $('#ps-age').value], ['retireAge', $('#ps-retire-age').value], ['balance', $('#ps-balance').value],
        ['annual', $('#ps-annual').value], ['ret', $('#ps-return').value],
        ['annualPension', $('#ps-annual-pension').value], ['taxAge', $('#ps-tax-age').value],
        ['life', $('#ps-life').checked ? '1' : '0'], ['otherIncome', $('#ps-other-income').value]
      ];
      q.forEach(function (kv) { if (kv[1] !== '' && kv[1] != null) p.set(kv[0], kv[1]); });
      history.replaceState(null, '', location.pathname + '?' + p.toString());
    }
  }

  function applyQuery() {
    var p = new URLSearchParams(location.search);
    if (!p.has('income') && !p.has('tab')) return;
    if (p.has('tab')) setTab(p.get('tab'));
    if (p.has('incomeType')) {
      var r = $('input[name="ps-income-type"][value="' + p.get('incomeType') + '"]'); if (r) r.checked = true;
    }
    var map = [['income', '#ps-income'], ['pension', '#ps-pension'], ['irp', '#ps-irp'], ['isa', '#ps-isa'], ['isaPrior', '#ps-isa-prior'],
      ['age', '#ps-age'], ['retireAge', '#ps-retire-age'], ['balance', '#ps-balance'], ['annual', '#ps-annual'], ['ret', '#ps-return'],
      ['annualPension', '#ps-annual-pension'], ['taxAge', '#ps-tax-age'], ['otherIncome', '#ps-other-income']];
    map.forEach(function (kv) { var el = $(kv[1]); if (el && p.has(kv[0])) el.value = p.get(kv[0]); });
    if (p.has('youth') && $('#ps-youth')) $('#ps-youth').checked = p.get('youth') === '1';
    if (p.has('life') && $('#ps-life')) $('#ps-life').checked = p.get('life') === '1';
  }

  /* ---------- 복사 ---------- */
  function copyText(text, msg) {
    var done = function () { toast(msg || '복사했어요.'); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text, done); });
    } else fallbackCopy(text, done);
  }
  function fallbackCopy(text, done) {
    try {
      var ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select(); document.execCommand('copy'); document.body.removeChild(ta); done();
    } catch (e) { toast('복사가 되지 않았어요.'); }
  }
  var toastTimer = null;
  function toast(msg) {
    var el = $('#toast'); if (!el) return;
    el.textContent = msg; el.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { el.hidden = true; }, 2200);
  }

  function summaryText() {
    var tab = $('.tab-pill.is-active');
    var t = tab ? tab.getAttribute('data-tab') : 'credit';
    if (t === 'growth') {
      return '연금나침반 은퇴 적립 계산\n' +
        $('#gr-years').textContent + '\n' +
        '은퇴 시점 예상 적립액 ' + $('#gr-balance').textContent + ' (납입 원금 ' + $('#gr-principal').textContent + ' · 운용수익 ' + $('#gr-growth').textContent + ')\n' +
        '가정: ' + $('#gr-return-label').textContent;
    }
    if (t === 'tax') {
      return '연금나침반 연금 수령 세금 계산\n' +
        '연간 수령 ' + fmtMan(num($('#ps-annual-pension').value, 0)) + ' · ' + $('#tx-rate').textContent + '\n' +
        '예상 세금 ' + $('#tx-tax').textContent + ' · 세후 실수령 ' + $('#tx-net').textContent + '\n' +
        $('#tx-verdict').textContent;
    }
    return '연금나침반 세액공제 계산\n' +
      '공제 대상 ' + $('#cr-eligible').textContent + ' × ' + $('#cr-rate').textContent + '\n' +
      '예상 세액공제(환급) ' + $('#cr-credit').textContent + '\n' +
      '남은 기본 한도 ' + $('#cr-remaining').textContent + ' → 채우면 +' + $('#cr-extra').textContent + '\n' +
      $('#cr-note').textContent;
  }

  /* ---------- 배너 슬롯 렌더 ---------- */
  function renderSlots() {
    var kit = CFG.paidKit || {};
    var kitSlot = document.getElementById('paid-kit-slot');
    if (kitSlot) {
      if (kit.enabled && kit.url) {
        kitSlot.hidden = false;
        kitSlot.setAttribute('data-slot-state', 'active');
        kitSlot.innerHTML =
          '<aside class="promo-card promo-kit" id="paid-kit-card" aria-label="' + esc(kit.title || '연결 배너') + '">' +
            '<div class="promo-body">' +
              '<span class="promo-badge">' + esc(kit.badge || '추천') + '</span>' +
              '<h3 class="promo-title">' + esc(kit.title || '') + '</h3>' +
              '<p class="promo-desc">' + esc(kit.description || '') + '</p>' +
              (kit.note ? '<p class="promo-note">' + esc(kit.note) + '</p>' : '') +
            '</div>' +
            '<div class="promo-action">' +
              '<a class="btn btn-primary" id="paid-kit-cta" href="' + esc(kit.url) + '" target="_blank" rel="' + esc(kit.rel || 'noopener') + '">' + esc(kit.ctaLabel || '보러 가기') + '</a>' +
            '</div>' +
          '</aside>';
      } else {
        kitSlot.hidden = true; kitSlot.setAttribute('data-slot-state', 'off'); kitSlot.innerHTML = '';
      }
    }

    var cp = CFG.coupangBanner || {};
    var cpSlot = document.getElementById('coupang-banner-slot');
    if (cpSlot) {
      if (cp.enabled && cp.url) {
        cpSlot.hidden = false; cpSlot.setAttribute('data-slot-state', 'active');
        cpSlot.innerHTML =
          '<aside class="promo-card promo-coupang" id="coupang-banner" aria-label="' + esc(cp.title || '쿠팡 파트너스 배너') + '">' +
            (cp.imageUrl ? '<img class="promo-image" src="' + esc(cp.imageUrl) + '" alt="" loading="lazy">' : '') +
            '<div class="promo-body">' +
              '<span class="promo-badge promo-badge-coupang">' + esc(cp.badge || '쿠팡 파트너스') + '</span>' +
              '<h3 class="promo-title">' + esc(cp.title || '') + '</h3>' +
              '<p class="promo-desc">' + esc(cp.description || '') + '</p>' +
              '<p class="promo-disclosure" id="coupang-disclosure">' + esc(cp.disclosure || '') + '</p>' +
            '</div>' +
            '<div class="promo-action"><a class="btn btn-primary" id="coupang-cta" href="' + esc(cp.url) + '" target="_blank" rel="noopener sponsored">' + esc(cp.ctaLabel || '보러 가기') + '</a></div>' +
          '</aside>';
      } else {
        cpSlot.hidden = true; cpSlot.setAttribute('data-slot-state', 'off'); cpSlot.innerHTML = '';
      }
    }

    var cm = CFG.coupangMidBanner || {};
    var cmSlot = document.getElementById('coupang-mid-slot');
    if (cmSlot) {
      if (cm.enabled && cm.url) {
        cmSlot.hidden = false; cmSlot.setAttribute('data-slot-state', 'active');
        cmSlot.innerHTML =
          '<a class="tip-pick" id="coupang-mid-card" href="' + esc(cm.url) + '" target="_blank" rel="noopener sponsored">' +
            (cm.kicker ? '<span class="tip-pick-kicker">' + esc(cm.kicker) + '</span>' : '') +
            '<span class="tip-pick-title">' + esc(cm.title || '') + '</span>' +
            '<span class="tip-pick-desc">' + esc(cm.description || '') + '</span>' +
            '<span class="tip-pick-more" id="coupang-mid-cta">' + esc(cm.ctaLabel || '자세히 보기') + ' <span aria-hidden="true">→</span></span>' +
            '<span class="tip-pick-foot"><span class="tip-pick-partner">쿠팡 파트너스</span><span id="coupang-mid-disclosure">' + esc(cm.disclosure || '') + '</span></span>' +
          '</a>';
      } else {
        cmSlot.hidden = true; cmSlot.setAttribute('data-slot-state', 'off'); cmSlot.innerHTML = '';
      }
    }
  }

  function renderAll() {
    renderCredit();
    renderGrowth();
    renderTax();
  }

  function init() {
    if (!$('#ps-calculator')) return;
    renderSlots();

    $all('.tab-pill').forEach(function (btn) {
      btn.addEventListener('click', function () {
        setTab(btn.getAttribute('data-tab'));
        setQuery();
      });
    });

    var form = $('#ps-form');
    if (form) {
      form.addEventListener('submit', function (e) { e.preventDefault(); renderAll(); setQuery(); });
      form.addEventListener('input', function () { renderAll(); setQuery(); });
      form.addEventListener('change', function () { renderAll(); setQuery(); });
    }
    $all('.chip-btn[data-income]').forEach(function (b) {
      b.addEventListener('click', function () { $('#ps-income').value = b.getAttribute('data-income'); renderAll(); setQuery(); });
    });
    $all('.chip-btn[data-pension]').forEach(function (b) {
      b.addEventListener('click', function () { $('#ps-pension').value = b.getAttribute('data-pension'); renderAll(); setQuery(); });
    });
    $all('.chip-btn[data-irp]').forEach(function (b) {
      b.addEventListener('click', function () { $('#ps-irp').value = b.getAttribute('data-irp'); renderAll(); setQuery(); });
    });
    $all('.chip-btn[data-annual-pension]').forEach(function (b) {
      b.addEventListener('click', function () { $('#ps-annual-pension').value = b.getAttribute('data-annual-pension'); renderAll(); setQuery(); });
    });

    var reset = $('#ps-reset');
    if (reset) reset.addEventListener('click', function () {
      setTimeout(function () { renderAll(); setQuery(); toast('처음 값으로 되돌렸어요.'); }, 0);
    });
    $all('#copy-result, [data-copy-target]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var target = btn.getAttribute('data-copy-target');
        if (target) setTab(target);
        copyText(summaryText(), '결과를 복사했어요.');
      });
    });
    $all('#copy-link, #copy-link-2, #copy-link-3').forEach(function (btn) {
      btn.addEventListener('click', function () { setQuery(); copyText(location.href.split('#')[0], '링크를 복사했어요.'); });
    });

    applyQuery();
    renderAll();
  }

  window.PensionCompass = {
    POLICY: POLICY,
    calcCredit: calcCredit,
    calcGrowth: calcGrowth,
    calcPensionTax: calcPensionTax,
    pensionIncomeDeduction: pensionIncomeDeduction,
    fmtWon: fmtWon,
    fmtMan: fmtMan
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
