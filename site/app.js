/* Hal Fiyat Radarı - static dashboard, no dependencies. */
(function () {
  "use strict";

  var MONTHS = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];
  var MONTHS_LONG = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
  var SVGNS = "http://www.w3.org/2000/svg";
  var state = { data: null, series: null, product: null, years: 3 };
  var tip = document.getElementById("tip");

  function num(x, d) {
    if (x === null || x === undefined || isNaN(x)) return "-";
    return Number(x).toLocaleString("tr-TR", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function money(x) { return num(x, 2) + " TL"; }
  function pct(x) {
    if (x === null || x === undefined || isNaN(x)) return "-";
    var s = x > 0 ? "▲ " : x < 0 ? "▼ " : "";
    return s + "%" + num(Math.abs(x), 1);
  }
  function dateTr(iso) {
    var d = new Date(iso + "T00:00:00");
    return d.getDate() + " " + MONTHS_LONG[d.getMonth()] + " " + d.getFullYear();
  }
  function el(tag, attrs, parent) {
    var e = document.createElementNS(SVGNS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function h(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function showTip(html, x, y) {
    tip.innerHTML = html;
    tip.hidden = false;
    var w = tip.offsetWidth, hh = tip.offsetHeight;
    var left = Math.min(window.innerWidth - w - 8, Math.max(8, x + 12));
    var top = y - hh - 12 < 8 ? y + 16 : y - hh - 12;
    tip.style.left = left + "px";
    tip.style.top = top + "px";
  }
  function hideTip() { tip.hidden = true; }

  function niceTicks(min, max, n) {
    var span = max - min || 1;
    var step = Math.pow(10, Math.floor(Math.log10(span / n)));
    var err = span / n / step;
    if (err >= 7.5) step *= 10; else if (err >= 3.5) step *= 5; else if (err >= 1.5) step *= 2;
    var ticks = [];
    for (var v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) ticks.push(v);
    return ticks;
  }

  /* ---------------- price chart with forecast band ---------------- */
  function drawPrice() {
    var box = document.getElementById("price-chart");
    box.innerHTML = "";
    var p = state.product;
    var s = state.series[p.name];
    if (!s) return;
    var cutoff = new Date(s.w[s.w.length - 1] + "T00:00:00");
    cutoff.setFullYear(cutoff.getFullYear() - state.years);
    var pts = [];
    for (var i = 0; i < s.w.length; i++) {
      var d = new Date(s.w[i] + "T00:00:00");
      if (d >= cutoff) pts.push({ d: d, v: s.p[i], iso: s.w[i] });
    }
    var fc = p.forecast.map(function (f) {
      return { d: new Date(f.target_week + "T00:00:00"), v: f.forecast, lo: f.lo, hi: f.hi, iso: f.target_week };
    });
    var W = box.clientWidth, H = box.clientHeight;
    var m = { l: 46, r: 12, t: 10, b: 24 };
    var x0 = pts[0].d.getTime(), x1 = (fc.length ? fc[fc.length - 1].d : pts[pts.length - 1].d).getTime();
    var vals = pts.map(function (q) { return q.v; });
    fc.forEach(function (f) { vals.push(f.lo, f.hi); });
    var ymin = Math.min.apply(null, vals), ymax = Math.max.apply(null, vals);
    var pad = (ymax - ymin) * 0.08 || 1;
    ymin = Math.max(0, ymin - pad); ymax += pad;
    function X(t) { return m.l + (t - x0) / (x1 - x0 || 1) * (W - m.l - m.r); }
    function Y(v) { return m.t + (1 - (v - ymin) / (ymax - ymin)) * (H - m.t - m.b); }

    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, "aria-hidden": "true" }, box);
    var gAxis = el("g", { class: "axis" }, svg);
    niceTicks(ymin, ymax, 4).forEach(function (t) {
      el("line", { class: "gridline", x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t) }, gAxis);
      var tx = el("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, gAxis);
      tx.textContent = num(t, t < 10 ? 1 : 0);
    });
    // year / month ticks
    var start = new Date(x0), end = new Date(x1);
    var monthsSpan = (end.getFullYear() - start.getFullYear()) * 12 + end.getMonth() - start.getMonth();
    var every = monthsSpan > 30 ? 12 : monthsSpan > 14 ? 3 : 2;
    var cur = new Date(start.getFullYear(), start.getMonth() + 1, 1);
    var lastX = -100;
    while (cur <= end) {
      if (cur.getMonth() % every === 0) {
        var xx = X(cur.getTime());
        if (xx - lastX > 40 && xx < W - m.r - 10) {
          var t = el("text", { x: xx, y: H - 6, "text-anchor": "middle" }, gAxis);
          t.textContent = every === 12 || cur.getMonth() === 0 ? String(cur.getFullYear()) : MONTHS[cur.getMonth()];
          lastX = xx;
        }
      }
      cur.setMonth(cur.getMonth() + 1);
    }

    var last = pts[pts.length - 1];
    if (fc.length) {
      var band = "M" + X(last.d.getTime()) + "," + Y(last.v);
      fc.forEach(function (f) { band += "L" + X(f.d.getTime()) + "," + Y(f.hi); });
      for (var j = fc.length - 1; j >= 0; j--) band += "L" + X(fc[j].d.getTime()) + "," + Y(fc[j].lo);
      band += "Z";
      el("path", { class: "band", d: band }, svg);
      var fl = "M" + X(last.d.getTime()) + "," + Y(last.v);
      fc.forEach(function (f) { fl += "L" + X(f.d.getTime()) + "," + Y(f.v); });
      el("path", { class: "fc-line", d: fl }, svg);
    }
    // break the line across gaps longer than 3 weeks (out of season)
    var dstr = "", prev = null;
    pts.forEach(function (q) {
      var gap = prev && (q.d - prev.d) > 25 * 864e5;
      dstr += (prev === null || gap ? "M" : "L") + X(q.d.getTime()).toFixed(1) + "," + Y(q.v).toFixed(1);
      prev = q;
    });
    el("path", { class: "line", d: dstr }, svg);

    var cross = el("line", { class: "cross", y1: m.t, y2: H - m.b, visibility: "hidden" }, svg);
    var dot = el("circle", { class: "dot", r: 5, visibility: "hidden" }, svg);
    var all = pts.map(function (q) { return { d: q.d, v: q.v, iso: q.iso, kind: "obs" }; })
      .concat(fc.map(function (f) { return { d: f.d, v: f.v, lo: f.lo, hi: f.hi, iso: f.iso, kind: "fc" }; }));
    var hit = el("rect", { x: m.l, y: 0, width: W - m.l - m.r, height: H, fill: "transparent" }, svg);
    function move(ev) {
      var rect = svg.getBoundingClientRect();
      var cx = (ev.touches ? ev.touches[0].clientX : ev.clientX) - rect.left;
      var best = null, bd = Infinity;
      all.forEach(function (q) { var dd = Math.abs(X(q.d.getTime()) - cx); if (dd < bd) { bd = dd; best = q; } });
      if (!best) return;
      var bx = X(best.d.getTime()), by = Y(best.v);
      cross.setAttribute("x1", bx); cross.setAttribute("x2", bx); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", bx); dot.setAttribute("cy", by); dot.setAttribute("visibility", "visible");
      var html = best.kind === "obs"
        ? "<b>" + dateTr(best.iso) + " haftası</b><br>" + money(best.v) + " / " + p.unit
        : "<b>Tahmin: " + dateTr(best.iso) + " haftası</b><br>" + money(best.v) + " / " + p.unit +
          "<br>%80 aralık: " + money(best.lo) + " – " + money(best.hi);
      showTip(html, rect.left + bx, rect.top + by);
    }
    function leave() { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); hideTip(); }
    hit.addEventListener("mousemove", move);
    hit.addEventListener("touchstart", move, { passive: true });
    hit.addEventListener("touchmove", move, { passive: true });
    hit.addEventListener("mouseleave", leave);
    hit.addEventListener("touchend", leave);
    box.setAttribute("aria-label", p.name + " haftalık fiyat grafiği, son fiyat " + money(last.v));
  }

  /* ---------------- seasonal index bars (diverging around 1.00) ---------------- */
  function drawSeason() {
    var box = document.getElementById("season-chart");
    box.innerHTML = "";
    var sea = state.product.seasonal;
    if (!sea) { box.appendChild(h("p", "note", "Bu ürün için yeterli geçmiş yok.")); return; }
    var W = box.clientWidth, H = box.clientHeight, m = { l: 34, r: 6, t: 8, b: 20 };
    var vals = [];
    for (var k = 1; k <= 12; k++) if (sea[k] !== undefined) vals.push(sea[k]);
    var dev = Math.max(0.05, Math.max.apply(null, vals.map(function (v) { return Math.abs(v - 1); }))) * 1.1;
    function Y(v) { return m.t + (1 - (v - (1 - dev)) / (2 * dev)) * (H - m.t - m.b); }
    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, "aria-hidden": "true" }, box);
    var g = el("g", { class: "axis" }, svg);
    [1 - dev * 0.8, 1, 1 + dev * 0.8].forEach(function (t) {
      var tx = el("text", { x: m.l - 4, y: Y(t) + 4, "text-anchor": "end" }, g);
      tx.textContent = num(t, 2);
    });
    var bw = (W - m.l - m.r) / 12;
    for (var i = 1; i <= 12; i++) {
      var x = m.l + (i - 1) * bw;
      var lab = el("text", { x: x + bw / 2, y: H - 5, "text-anchor": "middle" }, g);
      lab.textContent = bw < 28 ? MONTHS[i - 1].charAt(0) : MONTHS[i - 1];
      var v = sea[i];
      if (v === undefined) continue;
      var y0 = Y(1), y1 = Y(v);
      var r = el("rect", {
        class: v >= 1 ? "bar-up" : "bar-down", x: x + bw * 0.18, width: bw * 0.64,
        y: Math.min(y0, y1), height: Math.max(1, Math.abs(y1 - y0)), rx: 2
      }, svg);
      (function (month, val, rect) {
        function show(ev) {
          var bb = rect.getBoundingClientRect();
          showTip("<b>" + MONTHS_LONG[month - 1] + "</b><br>Endeks " + num(val, 2) +
            " (" + (val >= 1 ? "eğilimin %" + num((val - 1) * 100, 0) + " üstü" : "eğilimin %" + num((1 - val) * 100, 0) + " altı") + ")",
            bb.left + bb.width / 2, bb.top);
        }
        rect.addEventListener("mousemove", show);
        rect.addEventListener("touchstart", show, { passive: true });
        rect.addEventListener("mouseleave", hideTip);
      })(i, v, r);
    }
    el("line", { class: "baseline", x1: m.l, x2: W - m.r, y1: Y(1), y2: Y(1) }, svg);
  }

  function renderProduct() {
    var p = state.product;
    var stats = document.getElementById("product-stats");
    stats.innerHTML = "";
    var f4 = p.forecast.length ? p.forecast[p.forecast.length - 1] : null;
    [
      ["Son hafta", money(p.price) + " / " + p.unit],
      ["Haftalık", pct(p.wow)],
      ["Yıllık", pct(p.yoy)],
      ["4 hafta sonra (tahmin)", f4 ? money(f4.forecast) : "-"]
    ].forEach(function (kv) {
      var d = h("div", "stat");
      d.appendChild(h("div", "k", kv[0]));
      d.appendChild(h("div", "v", kv[1]));
      stats.appendChild(d);
    });
    drawPrice();
    drawSeason();
  }

  function selectProduct(name) {
    state.product = state.data.products.find(function (q) { return q.name === name; }) || state.data.products[0];
    document.getElementById("product-select").value = state.product.name;
    try { history.replaceState(null, "", "#" + encodeURIComponent(state.product.name)); } catch (e) { /* file:// */ }
    renderProduct();
  }

  function renderMovers() {
    var mv = state.data.movers;
    var up = mv.filter(function (r) { return r.wow_pct > 0; }).slice(0, 8);
    var down = mv.filter(function (r) { return r.wow_pct < 0; }).sort(function (a, b) { return a.wow_pct - b.wow_pct; }).slice(0, 8);
    var maxAbs = Math.max.apply(null, mv.map(function (r) { return Math.abs(r.wow_pct); }).concat([1]));
    function fill(listId, rows, cls) {
      var ol = document.getElementById(listId);
      ol.innerHTML = "";
      rows.forEach(function (r) {
        var li = h("li", cls);
        li.appendChild(h("span", "name", r.canonical));
        li.appendChild(h("span", "chg", pct(r.wow_pct)));
        var tr = h("div", "track"), f = h("div", "fill");
        f.style.width = Math.max(2, Math.abs(r.wow_pct) / maxAbs * 100) + "%";
        tr.appendChild(f); li.appendChild(tr);
        li.appendChild(h("span", "sub", money(r.prev_price) + " → " + money(r.price) + " / " + r.unit));
        li.addEventListener("click", function () {
          selectProduct(r.canonical);
          document.getElementById("h-product").scrollIntoView({ behavior: "smooth" });
        });
        ol.appendChild(li);
      });
      if (!rows.length) ol.appendChild(h("li", "sub", "Yok"));
    }
    fill("movers-up", up, "up");
    fill("movers-down", down, "down");
    document.getElementById("movers-week").textContent = dateTr(state.data.meta.week) + " haftası, önceki haftaya göre";
  }

  function renderAnomalies() {
    var tb = document.querySelector("#anomaly-table tbody");
    tb.innerHTML = "";
    var rows = state.data.anomalies;
    if (!rows.length) {
      var tr0 = document.createElement("tr");
      var td0 = h("td", "", "Son 12 haftada olağan dışı hareket yok."); td0.colSpan = 5;
      tr0.appendChild(td0); tb.appendChild(tr0); return;
    }
    rows.slice(0, 20).forEach(function (r) {
      var tr = document.createElement("tr");
      tr.appendChild(h("td", "", dateTr(r.week)));
      var td = h("td"); var a = h("a", "", r.canonical); a.href = "#" + encodeURIComponent(r.canonical);
      a.addEventListener("click", function (e) { e.preventDefault(); selectProduct(r.canonical); document.getElementById("h-product").scrollIntoView({ behavior: "smooth" }); });
      td.appendChild(a); tr.appendChild(td);
      tr.appendChild(h("td", "num", pct(r.change_pct)));
      tr.appendChild(h("td", "num", money(r.price)));
      tr.appendChild(h("td", "num", num(r.z, 1)));
      tb.appendChild(tr);
    });
  }

  function renderBacktest() {
    var tb = document.querySelector("#backtest-table tbody");
    tb.innerHTML = "";
    var by = {};
    state.data.backtest.forEach(function (r) { (by[r.h] = by[r.h] || {})[r.model] = r; });
    Object.keys(by).sort().forEach(function (hz) {
      var r = by[hz], tr = document.createElement("tr");
      tr.appendChild(h("td", "", hz + " hafta"));
      var best = ["naive", "seasonal_naive", "gbm"].reduce(function (a, b) { return r[a].mape <= r[b].mape ? a : b; });
      ["naive", "seasonal_naive", "gbm"].forEach(function (k) {
        tr.appendChild(h("td", "num" + (k === best ? " best" : ""), "%" + num(r[k].mape, 1)));
      });
      tr.appendChild(h("td", "num", "%" + num(r.gbm.coverage80, 0)));
      tb.appendChild(tr);
    });
  }

  function renderSummary() {
    var s = state.data.summary;
    document.getElementById("summary-text").textContent = s.text;
    var who = s.provider === "template" ? "şablonla" : (s.provider === "claude" ? "Claude ile" : "yerel modelle (" + s.provider + ")");
    document.getElementById("summary-note").textContent =
      "Rakamların tümü koddan hesaplandı; metin " + who + " yazıldı ve her sayısı olgularla karşılaştırılarak doğrulandı.";
  }

  function init(data, series) {
    state.data = data; state.series = series;
    var meta = data.meta;
    document.getElementById("meta").textContent =
      "Son veri: " + dateTr(meta.latest_day) + " · " + meta.products_tracked + " ürün izleniyor · " +
      dateTr(meta.first_day).split(" ").pop() + "'ten beri " + num(meta.raw_rows, 0) + " fiyat kaydı";
    var sel = document.getElementById("product-select");
    var groups = {};
    data.products.forEach(function (p) { (groups[p.category] = groups[p.category] || []).push(p); });
    Object.keys(groups).sort().forEach(function (c) {
      var og = document.createElement("optgroup"); og.label = c;
      groups[c].sort(function (a, b) { return a.name.localeCompare(b.name, "tr"); }).forEach(function (p) {
        var o = document.createElement("option"); o.value = p.name; o.textContent = p.name; og.appendChild(o);
      });
      sel.appendChild(og);
    });
    sel.addEventListener("change", function () { selectProduct(sel.value); });
    document.querySelectorAll(".seg button").forEach(function (b) {
      b.addEventListener("click", function () {
        document.querySelectorAll(".seg button").forEach(function (o) { o.setAttribute("aria-pressed", "false"); });
        b.setAttribute("aria-pressed", "true");
        state.years = Number(b.dataset.range);
        drawPrice();
      });
    });
    renderSummary();
    renderMovers();
    renderAnomalies();
    renderBacktest();
    var initial = decodeURIComponent(location.hash.slice(1)) || (data.movers[0] && data.movers[0].canonical) || "Domates";
    selectProduct(data.products.some(function (p) { return p.name === initial; }) ? initial : "Domates");
    var rt;
    window.addEventListener("resize", function () { clearTimeout(rt); rt = setTimeout(renderProduct, 150); });
  }

  Promise.all([
    fetch("data/dashboard.json").then(function (r) { return r.json(); }),
    fetch("data/series.json").then(function (r) { return r.json(); })
  ]).then(function (res) { init(res[0], res[1]); })
    .catch(function (e) { document.getElementById("meta").textContent = "Veri yüklenemedi: " + e; });
})();
