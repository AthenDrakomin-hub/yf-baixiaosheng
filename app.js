/* =========================================================================
   YF 百晓生 · 控制台渲染层
   纯静态、零构建：数据来自 data/*.js（window.YF_DATA），字段口径 = data-contract.md
   ========================================================================= */
(function () {
  'use strict';

  var DATA = window.YF_DATA || {};
  var MANIFEST = normalizeManifest(window.YF_MANIFEST);

  var state = {
    date: MANIFEST.default_date || Object.keys(DATA)[0],
    zone: 'a_share',
    mode: null,          // null = 跟随报告档位；'attack' / 'balanced' / 'defense' = 手动覆盖
    slot: null,          // 报告时段
    anim: true
  };

  /* ---------------- 小工具 ---------------- */
  function el(tag, attrs) {
    var node = document.createElement(tag);
    if (attrs) {
      for (var k in attrs) {
        var v = attrs[k];
        if (v === null || v === undefined || v === false) continue;
        if (k === 'class') node.className = v;
        else if (k === 'html') node.innerHTML = v;
        else if (k === 'text') node.textContent = v;
        else if (k === 'style') node.setAttribute('style', v);
        else if (k.slice(0, 2) === 'on') node.addEventListener(k.slice(2).toLowerCase(), v);
        else node.setAttribute(k, v === true ? '' : v);
      }
    }
    for (var i = 2; i < arguments.length; i++) add(node, arguments[i]);
    return node;
  }
  function add(node, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) { child.forEach(function (c) { add(node, c); }); return; }
    node.appendChild(child.nodeType ? child : document.createTextNode(String(child)));
  }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function yi(v, d) { // 元 → 亿元
    if (v === null || v === undefined) return '—';
    return (v / 1e8).toFixed(d === undefined ? 1 : d);
  }
  function pct(v, d) {
    if (v === null || v === undefined) return '—';
    return (v > 0 ? '+' : '') + v.toFixed(d === undefined ? 2 : d) + '%';
  }
  function plain(v, d) { return v === null || v === undefined ? '—' : v.toFixed(d === undefined ? 2 : d); }
  function cn(n) { return ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十'][n] || String(n); }
  function dirClass(v) { return v > 0 ? 'up' : v < 0 ? 'down' : 'mut'; }
  function hhmm(iso) { return iso.slice(11, 16); }
  function mmdd(iso) { return iso.slice(5, 10); }

  var day = null;

  var DISC = '本内容由 YF 智能财经百晓生基于公开市场数据自动生成，仅供研究参考，不构成任何投资建议或买卖要约。文中涉及的个股、板块仅为数据分析与案例说明，不代表推荐。数据来源于公开渠道，可能存在延迟、缺失或口径差异，请以交易所及上市公司公告为准。任何依据本内容作出的投资决策，由投资者自行承担全部风险与后果。市场有风险，投资需谨慎。';

  /* ---------------- 面板 ---------------- */
  var pi = 0;
  function panel(opt) {
    var i = pi++;
    var head = el('div', { class: 'panel-h' },
      el('p', { class: 'pt' }, opt.title, opt.sub ? el('small', {}, opt.sub) : null),
      opt.readout ? el('p', { class: 'pr', title: opt.readoutTitle || opt.readout }, opt.readout) : null
    );
    var p = el('div', {
      class: 'panel' + (opt.plain ? '' : ' span-' + opt.span) + (state.anim ? '' : ' still'),
      'data-ui': opt.ui === false ? null : '1',
      style: state.anim ? '--i:' + i : '--i:0',
      'data-panel': opt.id
    }, head);
    (opt.body || []).forEach(function (b) { add(p, b); });
    return p;
  }
  // 空态必须显式陈述，不留白
  function emptyBox(what, why) {
    return el('div', { class: 'empty-box' },
      el('p', { class: 'empty-t' }, what),
      why ? el('p', { class: 'empty-y' }, why) : null
    );
  }
  function has(v) { return v !== null && v !== undefined; }

  function readout(env, extra) {    if (!env) return '';
    var t = env.data_as_of ? env.data_as_of.slice(11, 19) : '';
    var s = env.source && env.source.name ? env.source.name.replace(/^eastmoney_/, '') : '';
    var lat = env.source && env.source.latency_ms != null ? env.source.latency_ms + 'ms' : '';
    return [t, s, lat, extra].filter(Boolean).join(' · ');
  }

  /* ---------------- markdown ---------------- */
  function mdInline(s) {
    return esc(s)
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<strong>$1</strong>');
  }
  function mdToHtml(src) {
    var lines = String(src || '').split(/\r?\n/);
    var out = [];
    var list = null;
    var table = null;

    function flushList() { if (list) { out.push('<ul>' + list.join('') + '</ul>'); list = null; } }
    function flushTable() {
      if (table && table.rows.length) {
        var head = table.rows[0];
        var body = table.rows.slice(1);
        out.push('<table><thead><tr>' + head.map(function (c) { return '<th>' + mdInline(c) + '</th>'; }).join('') + '</tr></thead><tbody>' +
          body.map(function (r) {
            return '<tr>' + r.map(function (c) { return '<td>' + mdInline(c) + '</td>'; }).join('') + '</tr>';
          }).join('') + '</tbody></table>');
      }
      table = null;
    }
    function splitRow(line) {
      return line.replace(/^\s*\|/, '').replace(/\|\s*$/, '').split('|').map(function (c) { return c.trim(); });
    }

    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      var t = line.trim();
      if (!t) { flushList(); flushTable(); continue; }
      if (/^\|/.test(t)) {
        var cells = splitRow(t);
        if (cells.every(function (c) { return /^:?-{2,}:?$/.test(c) || c === ''; })) continue;
        if (!table) { flushList(); table = { rows: [] }; }
        table.rows.push(cells);
        continue;
      }
      flushTable();
      if (/^#{2,4}\s/.test(t)) { flushList(); out.push('<h3>' + mdInline(t.replace(/^#{2,4}\s+/, '')) + '</h3>'); continue; }
      if (/^>\s?/.test(t)) { flushList(); out.push('<blockquote>' + mdInline(t.replace(/^>\s?/, '')) + '</blockquote>'); continue; }
      if (/^[-*]\s+/.test(t) || /^\d+\.\s+/.test(t)) {
        if (!list) list = [];
        list.push('<li>' + mdInline(t.replace(/^([-*]|\d+\.)\s+/, '')) + '</li>');
        continue;
      }
      flushList();
      out.push('<p>' + mdInline(t) + '</p>');
    }
    flushList(); flushTable();
    return out.join('');
  }

  /* =======================================================================
     数据装载：样例口径（day-*.js）与真实口径（dashboard.json）共用一套面板
     —— 只做「读什么、怎么映射」，不改面板的信息结构与域名契约。
     —— 缺失字段一律保持 null，不填 0、不猜字段名。
     ======================================================================= */
  function normalizeManifest(m) {
    m = m || {};
    var dates = (m.trade_dates || m.dates || Object.keys(DATA)).slice().sort();
    var def = m.default_date || m.latest || dates[dates.length - 1];
    return { trade_dates: dates, default_date: def, generated_at: m.generated_at || null };
  }

  // dashboard.json 的顶层形状标记
  function isDashboard(o) {
    return !!o && (o.offline === true || 'scan' in o || 'linkage' in o || 'x_ai_theme' in o && Array.isArray(o.x_ai_theme && o.x_ai_theme.layers));
  }

  // 真实数据的 AI 主题块是「层 × 指标」，样例是「层 × 细分主题」；映射成面板认的行列
  function adaptAiTheme(raw) {
    if (!raw || !Array.isArray(raw.layers)) return null;
    var layers = raw.layers;
    var byName = {};
    layers.forEach(function (l) { byName[l.layer] = l; });
    return {
      note: raw.note || null,
      columns: ['事件数', '最高强度'],
      layers: layers.map(function (l) {
        return {
          name: l.layer,
          events: l.events == null ? null : l.events,
          intensity_max: l.intensity_max == null ? null : l.intensity_max,
          values: [l.events == null ? null : l.events, l.intensity_max == null ? null : l.intensity_max],
          direction: l.direction || null
        };
      }),
      chain: (raw.chain || []).map(function (name) {
        var hit = byName[name];
        return {
          label: name,
          sub: hit ? (hit.events == null ? '事件数未取到' : hit.events + ' 条事件') : '未匹配到层数据',
          strength: hit ? hit.intensity_max : null,
          lag: null
        };
      }),
      catalysts: (raw.catalysts || []).map(function (c) {
        return {
          when: null,
          item: c.title || c.event_id || '未取到标题',
          why: (c.event_type || '—') + (c.intensity == null ? ' · 强度未取到' : ' · 强度 ' + c.intensity)
        };
      })
    };
  }

  // 真实数据里 report_type 写成 premarket / evening（无下划线），契约枚举是 pre_market / close_review；
  // 适配层负责对齐，面板只认契约枚举。
  var REPORT_TYPE_MAP = {
    premarket: 'pre_market', pre_market: 'pre_market',
    openbell: 'open_bell', open_bell: 'open_bell',
    midday: 'midday',
    evening: 'close_review', close_review: 'close_review',
    event_flash: 'event_flash'
  };
  function adaptReports(raw) {
    if (!raw || !raw.records) return raw;
    var recs = raw.records.map(function (r) {
      var o = {};
      for (var k in r) if (Object.prototype.hasOwnProperty.call(r, k)) o[k] = r[k];
      o.report_type = REPORT_TYPE_MAP[r.report_type] || r.report_type;
      return o;
    });
    return { schema_version: raw.schema_version, entity: raw.entity, zone: raw.zone, trade_date: raw.trade_date, data_as_of: raw.data_as_of, source: raw.source, count: recs.length, records: recs };
  }

  // 真实 x_series 形如 { hkHSI: { points: [{ts, price, volume}] }, sh000001: … }
  // 面板要的是 { HSI: { name, prev_close, points: [number] } }
  function adaptSeries(raw, hkRecords) {
    if (!raw) return null;
    var ALIAS = { HSI: ['hkHSI', 'HSI'], HSTECH: ['hkHSTECH', 'HSTECH'] };
    var out = {};
    Object.keys(ALIAS).forEach(function (k) {
      var src = null;
      ALIAS[k].some(function (alias) { if (raw[alias]) { src = raw[alias]; return true; } return false; });
      if (!src || !Array.isArray(src.points) || !src.points.length) return;
      var pts = src.points.map(function (p) {
        if (typeof p === 'number') return p;
        return p && p.price !== undefined ? Number(p.price) : null;
      }).filter(function (v) { return v !== null && isFinite(v); });
      if (pts.length < 2) return;
      var rec = (hkRecords || []).find(function (r) { return r.code === k; });
      out[k] = {
        name: rec ? rec.name : k,
        prev_close: rec && has(rec.prev_close_hkd) ? rec.prev_close_hkd : null,
        open: pts[0],
        points: pts,
        ts: src.points.map(function (p) { return p && p.ts; }),
        is_partial: pts.length < 40
      };
    });
    return Object.keys(out).length ? out : null;
  }

  function adaptDashboard(raw) {
    var m = raw.meta || {};
    var idx = raw.x_index || [];
    var ff = raw.fund_flow || { records: [] };
    var d = {
      trade_date: raw.trade_date,
      is_dashboard: true,
      offline: !!raw.offline,
      meta: {
        schema_version: m.schema_version || '1.0.0',
        trade_date: raw.trade_date,
        generated_at: m.generated_at || null,
        data_as_of: m.data_as_of || null,
        session: m.session || null,
        session_label: m.session_label || (raw.offline ? '离线自检（不可对外）' : null),
        online: m.online === true,
        offline: !!raw.offline,
        refresh_seconds: m.refresh_seconds || 300,
        coverage: m.coverage == null ? null : m.coverage,
        amount_total: m.amount_total == null ? null : m.amount_total,
        quote_records: m.quote_records == null ? null : m.quote_records,
        quote_total: m.quote_total == null ? null : m.quote_total,
        quote_truncated: !!m.quote_truncated,
        stale_inputs: m.stale_inputs || [],
        stale_ratio: m.stale_ratio == null ? null : m.stale_ratio,
        sources: null,               // dashboard.json 未导出源健康明细
        data_gaps: m.data_gaps || []
      },
      x_index: idx.filter(function (x) { return x.market === 'INDEX_CN'; }),
      x_overseas: idx.filter(function (x) { return x.market !== 'INDEX_CN'; }),
      x_series: adaptSeries(raw.x_series, (raw.hk_quote && raw.hk_quote.records) || []),
      x_breadth: raw.x_breadth || null,
      quote: raw.quote || null,
      limit_up_pool: raw.limit_up_pool || null,
      lhb: raw.lhb || null,
      hk_quote: raw.hk_quote || null,
      event: raw.event || null,
      report: adaptReports(raw.report) || null,
      scan: raw.scan || null,
      linkage: raw.linkage || null,
      x_ai_theme: adaptAiTheme(raw.x_ai_theme),
      fund_flow: {
        records: (ff.records || []).filter(function (r) { return r.flow_type !== 'main' || r.scope === 'sector'; })
      }
    };
    d.has_margin = (ff.records || []).some(function (r) { return r.flow_type === 'margin'; });
    return d;
  }

  function loadDay(date) {
    var raw = DATA[date];
    if (!raw && window.YF_DASHBOARD) raw = window.YF_DASHBOARD;
    if (!raw) return null;
    return isDashboard(raw) ? adaptDashboard(raw) : raw;
  }

  /* ---------------- 派生计算 ---------------- */
  function poolRecords(d) { return (d.limit_up_pool.records || []).filter(function (r) { return r.code; }); }
  function poolSummary(d) { return (d.limit_up_pool.records || [])[0].summary; }

  function mo(d) { return d.report.records.find(function (r) { return r.report_type === 'close_review'; }) || d.report.records[0]; }
  function signal(d) { return mo(d).money_signal; }
  function activeMode(d) { return state.mode || signal(d).state; }
  var MODE_LABEL = { attack: '进攻', balanced: '均衡', defense: '防守' };
  var MODE_LIMIT = { attack: 5, balanced: 3, defense: 2 };

  function scoredPool(d) {
    var rows = poolRecords(d).filter(function (r) { return !r.is_broken; });
    function ranks(key) {
      var sorted = rows.slice().sort(function (a, b) { return (a[key] || 0) - (b[key] || 0); });
      var m = {};
      sorted.forEach(function (r, i) { m[r.code] = rows.length > 1 ? (i / (rows.length - 1)) * 100 : 100; });
      return m;
    }
    var rVr = ranks('vol_ratio'), rSeal = ranks('seal_ratio'), rTurn = ranks('turnover_rate'), rCon = ranks('consecutive_days');
    var tally = {};
    rows.forEach(function (r) { tally[r.industry] = (tally[r.industry] || 0) + 1; });
    var indMax = Math.max.apply(null, Object.keys(tally).map(function (k) { return tally[k]; }));
    return rows.map(function (r) {
      var s = 0.30 * rVr[r.code] + 0.25 * rSeal[r.code] + 0.20 * rTurn[r.code] + 0.15 * rCon[r.code] +
        0.10 * (tally[r.industry] / indMax) * 100;
      return {
        r: r,
        score: Math.round(s),
        high: (r.consecutive_days || 0) >= 3,
        reason: (r.consecutive_days > 1 ? cn(r.consecutive_days) + '板' : '首板') + ' · ' +
          ((r.reason_tags && r.reason_tags[0]) || r.industry || '—') + ' · ' + plain(r.vol_ratio) + ' 倍量'
      };
    }).sort(function (a, b) { return b.score - a.score; });
  }

  function ahRows(d) {
    var rows = d.hk_quote.records.filter(function (r) { return r.ah_premium_pct !== null && r.a_share_code; });
    var sorted = rows.slice().sort(function (a, b) { return b.ah_premium_pct - a.ah_premium_pct; });
    return rows.map(function (r) {
      var rank = sorted.indexOf(r);
      return { r: r, pctl: rows.length > 1 ? Math.round(((rows.length - 1 - rank) / (rows.length - 1)) * 100) : 50 };
    });
  }

  /* ---------------- SVG：K 线走势条 ---------------- */
  function spark(series, up) {
    var pts = series.points;
    var min = Math.min.apply(null, pts);
    var max = Math.max.apply(null, pts);
    var W = 300, H = 56, pad = 3;
    var span = max - min || 1;
    var d = pts.map(function (p, i) {
      var x = pad + (i / (pts.length - 1)) * (W - pad * 2);
      var y = pad + (1 - (p - min) / span) * (H - pad * 2);
      return (i ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1);
    }).join(' ');
    var area = d + ' L' + (W - pad) + ' ' + H + ' L' + pad + ' ' + H + ' Z';
    var lastX = (W - pad).toFixed(1);
    var lastY = (pad + (1 - (pts[pts.length - 1] - min) / span) * (H - pad * 2)).toFixed(1);
    var cls = up ? 'up' : 'down';
    return '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" role="img" aria-label="分时走势">' +
      '<line class="saxis" x1="0" y1="' + (H - pad) + '" x2="' + W + '" y2="' + (H - pad) + '"/>' +
      '<path class="sfill ' + cls + '" d="' + area + '"/>' +
      '<path class="sline ' + cls + '" d="' + d + '" vector-effect="non-scaling-stroke"/>' +
      '<circle class="sdot" cx="' + lastX + '" cy="' + lastY + '" r="2.6"/></svg>';
  }

  /* ---------------- 专区头 ---------------- */
  var ZONE_META = {
    a_share: { name: 'A 股', tail: '涨停梯队 · 情绪温度 · 量比选股' },
    hk_stock: { name: '港股', tail: '恒科走势 · 南向资金 · A-H 溢价' },
    trump: { name: '特朗普', tail: '事件 → 板块映射 · 观察窗口' },
    ai: { name: '人工智能', tail: '主题热力 · 产业链传导' },
    money_flow: { name: '金流', tail: '主力 / 南北向 / 两融 · 择时' }
  };

  function zoneClaim(d, zone) {
    if (zone === 'a_share') return mo(d).conclusion;
    if (zone === 'hk_stock') {
      var ahs = ahRows(d);
      var hs = (d.hk_quote && d.hk_quote.records) || [];
      var hst = hs.find(function (r) { return r.code === 'HSTECH'; });
      if (!ahs.length) {
        return 'A-H 溢价今日全空，换仓信号不触发；恒生科技 ' + (hst ? pct(hst.change_pct) : '涨跌未取到') +
          '，南向却仍在净买入——港股的价差逻辑今天给不出结论，只能看资金方向。';
      }
      return 'A-H 价差已经拉开到可换仓的区间：H 端便宜，南向连续净买入，恒科是主要受益方。';
    }
    if (zone === 'trump') {
      var evc = (d.event && d.event.records) || [];
      if (!evc.length) return '今日无事件入库，事件流与映射表都不出内容——这是没有事件，不是没有渲染。';
      return '关税压出口链、管制顶国产替代，两条线方向相反、强度接近，仓位必须分开押。';
    }
    if (zone === 'ai') return '钱在硬件、故事在应用，传导只走了第一棒；第二棒要等两个交易周，第三棒以前不追。';
    return '杠杆与南向同向，量能是唯一短板；档位维持均衡，不加速。';
  }

  function zoneLede(d, zone) {
    var sg = signal(d);
    var pool = poolSummary(d);
    var recs = poolRecords(d).filter(function (r) { return !r.is_broken; });
    var high = recs.filter(function (r) { return r.consecutive_days >= 3; }).length;
    var dates = MANIFEST.trade_dates.slice().sort();
    var idx = dates.indexOf(d.trade_date);
    var prevDay = idx > 0 ? loadDay(dates[idx - 1]) : null;
    var prevT = prevDay ? signal(prevDay).temperature : null;
    var prevPool = prevDay ? poolSummary(prevDay) : null;
    var br = d.x_breadth || null;
    var earn = br && (br.up_count + br.down_count) > 0 ? (br.up_count / (br.up_count + br.down_count)) * 100 : null;
    var gaps = (d.meta.data_gaps || []).length;

    if (zone === 'a_share') {
      var sameSnap = prevT !== null && Math.abs(sg.temperature - prevT) < 0.05 && prevPool &&
        Math.abs((prevPool.broken_rate || 0) - (pool.broken_rate || 0)) < 0.01;
      var head = '情绪温度 ' + plain(sg.temperature, sg.temperature >= 10 ? 0 : 1) + '（' + MODE_LABEL[sg.state] + '）' +
        (prevT !== null && !sameSnap ? '，较上一交易日 ' + (sg.temperature - prevT >= 0 ? '+' : '') + (sg.temperature - prevT).toFixed(1) : '') +
        '；炸板率 ' + plain(pool.broken_rate) + '%' + (prevPool && !sameSnap ? '（前一日 ' + plain(prevPool.broken_rate) + '%）' : '') +
        '，连板高度 ' + pool.max_consecutive + ' 板，涨停 ' + pool.limit_up_count + ' 家' +
        (earn === null ? '' : '，赚钱效应 ' + plain(earn, 1) + '%') + '。';
      var mid = '梯队的高位只有 ' + high + ' 只，二、三板 ' + (pool.distribution.second_board + pool.distribution.third_board) +
        ' 家，腰比顶结实——这是修复中段而不是启动初期的典型形状。';
      var tail = '本页全部结论基于 ' + (d.meta.data_as_of ? d.meta.data_as_of.slice(11, 16) : '未标注') + ' 的快照：' +
        (sg.components_used != null && sg.components_used < (sg.components_total || 4)
          ? '温度只由 ' + (sg.components_scope || '单一分量') + ' 一项得出（' + sg.components_used + '/' + (sg.components_total || 4) + '），不上仓位结论；'
          : '北向净买入不可得；') +
        '数据缺口共 ' + gaps + ' 项，逐条列在右侧「发布前自检」。' +
        (sameSnap ? ' 相邻两个快照的读数完全一致，涨跌对比因此不显示。' : '');
      return head + mid + tail;
    }

    if (zone === 'hk_stock') {
      var hs = (d.hk_quote && d.hk_quote.records) || [];
      function idxOf(code) { return hs.find(function (r) { return r.code === code; }); }
      var hsi = idxOf('HSI'), hst = idxOf('HSTECH');
      var ahs = ahRows(d);
      var parts = [];
      if (hsi && hst) {
        parts.push('恒指 ' + plain(hsi.price_hkd, 2) + '（' + pct(hsi.change_pct) + '）、恒生科技 ' + plain(hst.price_hkd, 2) +
          '（' + pct(hst.change_pct) + '）');
      } else {
        parts.push('指数点位未取到');
      }
      if (d.x_series) parts.push('分时序列可用');
      else parts.push('分时序列为空（x_series 未接入），走势条按空态渲染');
      if (ahs.length) {
        parts.push('A-H 溢价可算 ' + ahs.length + ' 只，最高 ' + ahs[0].r.name + ' ' + pct(ahs[0].r.ah_premium_pct));
      } else {
        parts.push('A-H 溢价今日全空——hk_quote 没有同时带 A 股代码与汇率的配对记录，换仓信号因此不触发');
      }
      return parts.join('；') + '。';
    }

    if (zone === 'trump') {
      var ev = (d.event && d.event.records) || [];
      if (!ev.length) return '今日无事件入库（event.records 为空），事件流与映射表都不出内容。';
      var by = function (k) { return ev.filter(function (e) { return e.direction === k; }).length; };
      var top = ev.slice().sort(function (a, b) { return b.intensity - a.intensity; })[0];
      return ev.length + ' 条事件入库：利空 ' + by('negative') + ' 条、利好 ' + by('positive') + ' 条、双向 ' + by('mixed') + ' 条；' +
        '最高强度 ' + top.intensity + '，类型 ' + typeLabel(top.event_type) + '。' +
        '每条强度都按「范围 + 力度 + 可信 + 新颖」四项求和，逐项可复算，不做人工拍定；' +
        '页面按时间取最近 10 条，完整清单在 run-log。';
    }

    if (zone === 'ai') {
      var ai = d.x_ai_theme;
      if (!ai || !ai.layers || !ai.layers.length) return 'x_ai_theme 为空，主题热力与传导链都不出内容。';
      var byLayer = function (name) { return ai.layers.find(function (l) { return l.name.indexOf(name) >= 0; }); };
      var hw = byLayer('算力硬件') || ai.layers[1];
      var app = byLayer('应用') || ai.layers[ai.layers.length - 1];
      return ai.layers.length + ' 层主题，样本 ' + ai.layers.reduce(function (a, l) { return a + (l.events || 0); }, 0) + ' 条事件。' +
        (hw ? hw.name + ' 最高强度 ' + (has(hw.intensity_max) ? hw.intensity_max : '未取到') + '；' : '') +
        (app ? app.name + ' 最高强度 ' + (has(app.intensity_max) ? app.intensity_max : '未取到') + '。' : '') +
        '热力网格按层 × 指标排，空层写「未取到」不填 0；传导链只给层级与事件数，时滞字段本数据集未导出。';
    }

    var main = ((d.fund_flow && d.fund_flow.records) || []).filter(function (r) { return r.flow_type === 'main'; });
    var inflow = main.filter(function (r) { return r.net_amount > 0; });
    var outflow = main.filter(function (r) { return r.net_amount < 0; });
    var nb = main.length ? ((d.fund_flow.records || []).filter(function (r) { return r.flow_type === 'northbound'; })[0]) : null;
    var mg = ((d.fund_flow && d.fund_flow.records) || []).filter(function (r) { return r.flow_type === 'margin'; })[0];
    return '板块池 ' + main.length + ' 个：净流入 ' + inflow.length + ' 个、合计 ' +
      (inflow.length ? yi(inflow.reduce(function (a, b) { return a + b.net_amount; }, 0)) + ' 亿' : '未取到') +
      '；' + (outflow.length
        ? '净流出 ' + outflow.length + ' 个、合计 ' + yi(Math.abs(outflow.reduce(function (a, b) { return a + b.net_amount; }, 0))) + ' 亿'
        : '没有净流出板块') + '。' +
      (nb ? '北向净买入不可得，只有 ' + (nb.data_granularity || '日频') + ' 口径的成交额；' : '北向未取到；') +
      (mg ? '两融余额 ' + (has(mg.margin_balance) ? yi(mg.margin_balance, 0) + ' 亿' : '未取到') + '。' : '两融本期未接入，温度因此只有 1/4 分量。');
  }
  function renderHead(d) {
    var head = document.getElementById('zoneHead');
    var meta = ZONE_META[state.zone];
    head.innerHTML = '';
    var chips = el('div', { class: 'zone-meta' });
    if (state.zone === 'a_share') {
      var rp = mo(d);
      add(chips, el('span', { class: 'chip solid' }, '报告 v' + rp.version));
      add(chips, el('span', { class: 'chip' }, '发布 ' + hhmm(rp.published_at)));
      add(chips, el('span', { class: 'chip ghost' }, '契约 ' + d.meta.schema_version));
    } else if (state.zone === 'money_flow') {
      var sg = signal(d);
      add(chips, el('span', { class: 'chip solid' }, '情绪 ' + sg.temperature));
      add(chips, el('span', { class: 'chip' }, MODE_LABEL[sg.state] + '档'));
    } else {
      add(chips, el('span', { class: 'chip' }, d.trade_date));
      add(chips, el('span', { class: 'chip ghost' }, '样例数据'));
    }
    add(head, el('div', { class: 'zh-top' },
      el('h1', {}, meta.name, el('em', {}, meta.tail)),
      chips
    ));
    add(head, el('p', { class: 'zone-claim' }, zoneClaim(d, state.zone)));
    add(head, el('p', { class: 'zone-lede' }, zoneLede(d, state.zone)));
  }

  /* =======================================================================
     A 股
     ======================================================================= */
  function panelIndices(d) {
    var strip = el('div', { class: 'strip' });
    (d.x_index || []).forEach(function (ix) {
      var c = ix.change_pct;
      add(strip, el('div', { class: 'ix' },
        el('span', { class: 'ix-t' }, ix.name),
        el('span', { class: 'ix-v' }, has(ix.price) ? plain(ix.price, 2) : '未取到'),
        el('span', { class: 'ix-c ' + dirClass(c) }, has(c) ? (c > 0 ? '▲ ' : c < 0 ? '▼ ' : '') + pct(c) : '涨跌未取到')
      ));
    });
    if (!(d.x_index || []).length) {
      add(strip, emptyBox('指数读数未取到', 'dashboard 的 x_index 中没有 INDEX_CN 记录。'));
    }
    var notes = [];
    if (has(d.meta.amount_total)) notes.push('成交额合计 ' + (d.meta.amount_total / 1e12).toFixed(2) + ' 万亿元');
    if (d.meta.quote_truncated) notes.push('个股快照截断：' + d.meta.quote_records + ' / ' + d.meta.quote_total + ' 条（面板只用指数与涨停池，不受影响）');
    var body = [strip];
    if (notes.length) body.push(el('p', { class: 'panel-note' }, notes.join('；') + '。'));
    if ((d.x_overseas || []).length) {
      var ov = el('div', { class: 'strip strip-sm' },
        d.x_overseas.map(function (o) {
          return el('div', { class: 'ix' },
            el('span', { class: 'ix-t' }, o.name + (o.is_proxy ? '（代理 ' + o.proxy_of + '）' : '')),
            el('span', { class: 'ix-c2 ' + dirClass(o.change_pct) }, has(o.change_pct) ? pct(o.change_pct) : '未取到')
          );
        }));
      body.push(el('p', { class: 'pt', style: 'font-size:13px;font-weight:500;color:var(--muted);margin-top:4px' }, '隔夜外盘 / 利率'));
      body.push(ov);
    }
    return panel({
      id: 'indices', span: 12, title: '指数读数',
      readout: readout(d.quote, d.x_index ? d.x_index.length + ' 项' : null),
      body: body
    });
  }

  var BANDS = [
    { from: 0, to: 40, key: 'defense', label: '防守' },
    { from: 40, to: 70, key: 'balanced', label: '均衡' },
    { from: 70, to: 100, key: 'attack', label: '进攻' }
  ];

  function arcPath(v1, v2, r) {
    function pt(v) {
      var t = (180 - v * 1.8) * Math.PI / 180;
      return [100 + r * Math.cos(t), 100 - r * Math.sin(t)];
    }
    var a = pt(v1), b = pt(v2);
    return 'M' + a[0].toFixed(2) + ' ' + a[1].toFixed(2) + ' A' + r + ' ' + r + ' 0 0 1 ' + b[0].toFixed(2) + ' ' + b[1].toFixed(2);
  }

  function gaugeSvg(temp, mode) {
    var r = 72;
    var parts = [];
    var bandWord = mode === 'attack' ? '追' : mode === 'defense' ? '退' : '持';
    parts.push('<svg class="gauge" viewBox="0 0 200 120" role="img" aria-label="情绪温度 ' + temp + '，' + MODE_LABEL[mode] + '档，判读为' + bandWord + '">');
    BANDS.forEach(function (b, i) {
      var on = b.key === mode;
      parts.push('<path class="band" d="' + arcPath(b.from + 0.8, b.to - 0.8, r) + '" style="stroke:' + (on ? 'var(--band-on)' : 'var(--band-' + (i + 1) + ')') + '"/>');
    });
    [40, 70].forEach(function (v) {
      var t = (180 - v * 1.8) * Math.PI / 180;
      var x1 = 100 + (r + 6) * Math.cos(t), y1 = 100 - (r + 6) * Math.sin(t);
      var x2 = 100 + (r + 11) * Math.cos(t), y2 = 100 - (r + 11) * Math.sin(t);
      var lx = 100 + (r + 21) * Math.cos(t), ly = 100 - (r + 21) * Math.sin(t);
      parts.push('<line class="tick" x1="' + x1.toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) + '"/>');
      parts.push('<text class="lab" x="' + lx.toFixed(1) + '" y="' + (ly + 3.5).toFixed(1) + '" text-anchor="middle">' + v + '</text>');
    });
    // 数值刻度在上、语义刻度在下：0—40 退 / 40—70 持 / 70—100 追
    parts.push('<text class="lab" x="' + (100 - (r + 20)) + '" y="114" text-anchor="middle">0</text>');
    parts.push('<text class="lab" x="' + (100 + (r + 20)) + '" y="114" text-anchor="middle">100</text>');
    [['退', 20], ['持', 55], ['追', 85]].forEach(function (p) {
      var t = (180 - p[1] * 1.8) * Math.PI / 180;
      var x = 100 + (r - 6) * Math.cos(t);
      var y = 100 - (r - 6) * Math.sin(t) + 3.5;
      parts.push('<text class="band-word" x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" text-anchor="middle">' + p[0] + '</text>');
    });
    parts.push('<g transform="rotate(' + (-(180 - temp * 1.8)).toFixed(1) + ' 100 100)"><g class="gauge-sweep">' +
      '<line class="needle" x1="100" y1="100" x2="' + (100 + r - 8) + '" y2="100"/></g></g>');
    parts.push('<circle class="hub" cx="100" cy="100" r="3.4"/>');
    parts.push('</svg>');
    return parts.join('');
  }

  // 一句话判读：档位 + 四分量相对位次 + 缺失说明
  var COMP_LABEL = { main_net_5d: '主力', margin_ratio: '两融', southbound: '南向', limit_up_structure: '涨停结构' };
  function thermoVerdict(sg, mode) {
    var c = sg.components || {};
    var keys = ['main_net_5d', 'margin_ratio', 'southbound', 'limit_up_structure'];
    var present = keys.filter(function (k) { return c[k] !== null && c[k] !== undefined; });
    var missing = keys.filter(function (k) { return c[k] === null || c[k] === undefined; });
    var used = sg.components_used != null ? sg.components_used : present.length;
    var total = sg.components_total || keys.length;
    var t = sg.temperature;
    var bandName = mode === 'attack' ? '追' : mode === 'defense' ? '退' : '持';
    var lo = mode === 'defense' ? 0 : mode === 'balanced' ? 40 : 70;
    var hi = mode === 'defense' ? 40 : mode === 'balanced' ? 70 : 100;

    var head = plain(t, t >= 10 ? 0 : 1) + ' 落在「' + bandName + '」区间（' + lo + '—' + hi + '）';
    if (mode === 'balanced') head += '，距 70 的「追」还差 ' + (70 - t).toFixed(0) + ' 分';
    else if (mode === 'attack') head += '，已过 70 的「追」线 ' + (t - 70).toFixed(0) + ' 分';
    else head += '，距 40 的「持」还差 ' + (40 - t).toFixed(0) + ' 分';

    if (used < total) {
      return head + '；但这一读数只由' + (sg.components_scope || present.map(function (k) { return COMP_LABEL[k]; }).join('、') || '单一分量') +
        '一项得出（' + used + '/' + total + '），' + missing.map(function (k) { return COMP_LABEL[k]; }).join('、') +
        '三项缺失，只能判断情绪强度、不能判断仓位。';
    }
    var sorted = present.slice().sort(function (a, b) { return c[a] - c[b]; });
    var lowK = sorted[0], highK = sorted[sorted.length - 1];
    return head + '；四个分量里' + COMP_LABEL[lowK] + '最低（' + Math.round(c[lowK]) + '）、' +
      COMP_LABEL[highK] + '最高（' + Math.round(c[highK]) + '），' +
      (c[lowK] < 55 ? '赚钱效应在扩散而杠杆没跟上——结构性修复，不是全面进攻。' : '分量之间没有明显背离，方向一致。');
  }

  function panelThermo(d) {
    var sg = signal(d);
    var mode = activeMode(d);
    var pool = poolSummary(d);
    var br = d.x_breadth || { up_count: 0, down_count: 0, limit_down_count: 0 };
    var earn = br.up_count + br.down_count > 0 ? (br.up_count / (br.up_count + br.down_count)) * 100 : null;
    var prev = null;
    var dates = MANIFEST.trade_dates.slice().sort();
    var idx = dates.indexOf(day.trade_date);
    if (idx > 0 && DATA[dates[idx - 1]]) {
      prev = signal(loadDay(dates[idx - 1])).temperature;
    }

    var stats = el('dl', { class: 'ladder-sum' },
      sumItem('涨停', pool ? pool.limit_up_count : null, '家'),
      sumItem('跌停', br.limit_down_count, '家'),
      sumItem('连板', pool ? pool.max_consecutive : null, '板'),
      sumItem('赚钱效应', earn === null ? null : plain(earn, 1), '%')
    );

    var body = el('div', { class: 'thermo' },
      el('div', { class: 'thermo-read' },
        el('div', { class: 'thermo-v' }, plain(sg.temperature, sg.temperature >= 10 ? 0 : 1), el('sup', {}, '/100')),
        el('div', { class: 'thermo-state' },
          el('span', { class: 'chip solid' }, MODE_LABEL[mode] + '档'),
          prev !== null && Math.abs(sg.temperature - prev) > 0.05
            ? el('span', { class: 'thermo-d' }, '较上一交易日 ' + (sg.temperature - prev >= 0 ? '+' : '') + (sg.temperature - prev).toFixed(1))
            : (prev !== null ? el('span', { class: 'thermo-d mut' }, '与上一快照相同') : null),
          state.mode ? el('span', { class: 'chip ghost' }, '手动覆盖') : el('span', { class: 'chip ghost' }, '跟随报告'),
          sg.low_confidence ? el('span', { class: 'chip' }, sg.low_confidence_label || '低置信') : null
        ),
        el('div', { class: 'thermo-comp' },
          comp('主力 5 日', sg.components.main_net_5d, 35),
          comp('两融占比', sg.components.margin_ratio, 25),
          comp('南向', sg.components.southbound, 20),
          comp('涨停结构', sg.components.limit_up_structure, 20)
        )
      ),
      el('div', { class: 'thermo-dial', html: gaugeSvg(sg.temperature, mode) })
    );

    var modes = el('div', { class: 'modes' });
    BANDS.forEach(function (b) {
      add(modes, el('button', {
        type: 'button',
        'aria-pressed': mode === b.key ? 'true' : 'false',
        onclick: function () { state.mode = state.mode === b.key ? null : b.key; renderZone(false); },
        title: '切换风控档位为' + b.label
      }, b.label, el('em', {}, b.from + '–' + b.to)));
    });

    return panel({
      id: 'thermo', span: 5, title: '情绪温度',
      sub: '0—100 · 四分量加权',
      readout: 'FLOW-01 · 分位数法',
      body: [
        stats, body,
        el('p', { class: 'verdict' }, thermoVerdict(sg, mode)),
        sg.position_available === false && sg.position_unavailable_text
          ? el('p', { class: 'panel-note warn-t' }, sg.position_unavailable_text) : null,
        modes,
        el('p', { class: 'panel-note' }, '温度 = 0.35×主力 5 日 + 0.25×两融 + 0.20×南向 + 0.20×涨停结构；缺失分量按剩余权重归一化，不填 50。'),
        el('p', { class: 'panel-note' }, '点档位即按 data-contract C4 预演选股约束：防守档 picks ≤ 2 且剔除「高位连板」。')
      ]
    });
  }
  function comp(label, v, w) {
    var has = v !== null && v !== undefined;
    return el('div', { class: 'comp' + (has ? '' : ' na') },
      el('span', { class: 'comp-l' }, label),
      el('span', { class: 'bar accent' }, el('i', { style: '--v:' + (has ? (v / 100).toFixed(3) : 0) + ';--d:' + (w % 5) })),
      el('span', { class: 'comp-v' }, has ? String(Math.round(v)) : '未取到')
    );
  }

  function panelLadder(d) {
    var recs = poolRecords(d).filter(function (r) { return !r.is_broken; });
    var sum = poolSummary(d);
    var byRung = {};
    recs.forEach(function (r) { (byRung[r.consecutive_days] = byRung[r.consecutive_days] || []).push(r); });
    var max = Math.max.apply(null, Object.keys(byRung).map(Number).concat([sum.max_consecutive]));
    var rungs = el('div', { class: 'rungs' });
    for (var n = max; n >= 1; n--) {
      var list = (byRung[n] || []).sort(function (a, b) { return b.seal_amount - a.seal_amount; });
      var bodyEl = el('div', { class: 'rung-body' + (list.length ? '' : ' empty'), style: '--k:' + (n - 1) });
      if (!list.length) add(bodyEl, el('span', { class: 'chip ghost' }, '本梯队无标的'));
      var CAP = 12;
      list.slice(0, CAP).forEach(function (r) {
        add(bodyEl, el('span', { class: 'pick-cell' + (n >= 3 ? ' hot' : ''), title: (r.reason_tags || []).join(' / ') || r.industry || '' },
          el('span', {}, r.name),
          el('span', { class: 'c n-id' }, r.code),
          el('span', { class: 's' }, has(r.seal_amount) ? yi(r.seal_amount) + '亿' : '未取到')
        ));
      });
      if (list.length > CAP) {
        add(bodyEl, el('span', { class: 'chip ghost' }, '另有 ' + (list.length - CAP) + ' 只未展开'));
      }
      add(rungs, el('div', { class: 'rung' },
        el('span', { class: 'rung-k' }, el('span', {}, cn(n)), el('small', {}, '板')),
        bodyEl
      ));
    }

    var summary = el('dl', { class: 'ladder-sum' },
      sumItem('涨停', sum.limit_up_count, '家'),
      sumItem('炸板', sum.broken_count, '家'),
      sumItem('炸板率', plain(sum.broken_rate), '%'),
      sumItem('连板高度', sum.max_consecutive, '板'),
      sumItem('封单合计', yi(sum.total_seal_amount, 0), '亿')
    );

    return panel({
      id: 'ladder', span: 7, title: '涨停梯队',
      sub: '按连板高度分组 · 阶梯即高度',
      readout: readout(d.limit_up_pool, sum.limit_up_count ? '样例 ' + recs.length + '/' + sum.limit_up_count + ' 条' : '全池 0 家'),
      body: [
        summary, rungs,
        el('p', { class: 'panel-note' }, '行首缩进按连板数递减，最高板在最外沿；高位板底色标注，供接力风险识别。仅展示样例收录的 ' +
          recs.length + ' 只，全池 ' + sum.limit_up_count + ' 家。')
      ]
    });
  }
  function sumItem(k, v, unit) {
    var has = v !== null && v !== undefined;
    return el('div', {}, el('dt', {}, k),
      el('dd', { class: has ? '' : 'mut' }, has ? String(v) : '未取到', has ? el('small', {}, unit) : null));
  }

  function panelPicks(d) {
    var rows = scoredPool(d).filter(function (x) { return x.score >= 60; }).slice(0, 12);
    var mode = activeMode(d);
    var limit = MODE_LIMIT[mode];
    var allowed = 0;

    var thead = el('thead', {}, el('tr', {},
      ['代码', '名称', '量比', '涨幅', '封单', '换手', '评分', '理由'].map(function (t, i) {
        return el('th', { class: i === 1 ? 'l' : '' }, t);
      })
    ));
    var tbody = el('tbody');
    rows.forEach(function (x) {
      var r = x.r;
      var pass = true, why = '';
      if (mode === 'defense' && x.high) { pass = false; why = 'C4 裁出 · 高位连板'; }
      else if (allowed >= limit) { pass = false; why = 'C4 裁出 · 超出上限'; }
      if (pass) allowed++;
      add(tbody, el('tr', { class: pass ? '' : 'culled' },
        el('td', { class: 'code n-id', 'data-l': '代码' }, r.code),
        el('td', { class: 'name l', 'data-l': '名称' }, r.name),
        el('td', { class: 'num', 'data-l': '量比' }, plain(r.vol_ratio)),
        el('td', { class: 'num up', 'data-l': '涨幅' }, pct(r.change_pct)),
        el('td', { class: 'num', 'data-l': '封单' }, yi(r.seal_amount) + '亿'),
        el('td', { class: 'num', 'data-l': '换手' }, plain(r.turnover_rate) + '%'),
        el('td', { class: 'num', 'data-l': '评分' }, String(x.score)),
        el('td', { class: 'why l', 'data-l': '理由' },
          why ? el('span', { class: 'chip' }, why) : null,
          x.reason
        )
      ));
    });

    return panel({
      id: 'picks', span: 8, title: '量比涨停选股榜',
      sub: '评分 ≥ 60 入选',
      ui: false,
      readout: '0.30 量比 + 0.25 封单 + 0.20 换手 + 0.15 连板 + 0.10 题材浓度',
      readoutTitle: '合成评分口径',
      body: [
        el('div', { class: 'tw t-wide' }, el('table', { class: 't' }, thead, tbody)),
        el('p', { class: 'panel-note' }, '当前档位 ' + MODE_LABEL[mode] + '：picks 上限 ' + limit +
          ' 只，本表 ' + allowed + ' 只放行、' + (rows.length - allowed) + ' 只按 C4 裁出（整行删除线）。')
      ]
    });
  }

  function panelLhb(d) {
    var all = ((d.lhb && d.lhb.records) || []).filter(function (r) { return has(r.net_buy); })
      .sort(function (a, b) { return Math.abs(b.net_buy) - Math.abs(a.net_buy); });
    var recs = all.slice(0, 6);
    var max = recs.length ? Math.max.apply(null, recs.map(function (r) { return Math.abs(r.net_buy); })) : 0;
    var list = el('div', { class: 'blist' });
    if (!recs.length) {
      add(list, emptyBox('龙虎榜未取到', 'lhb.records 为空或没有可用的买卖净额字段。'));
    }
    recs.forEach(function (r, i) {
      var v = max ? r.net_buy / max : 0;
      var pos = r.net_buy >= 0;
      add(list, el('div', { class: 'lrow' },
        el('div', { class: 'lrow-h' },
          el('span', { class: 'lrow-n' }, r.name, el('small', {}, r.code)),
          el('span', { class: 'lrow-v ' + dirClass(r.net_buy) }, (pos ? '+' : '') + yi(r.net_buy) + '亿')
        ),
        el('span', { class: 'dbar ' + (pos ? 'up' : 'down'), style: '--w:' + Math.abs(v).toFixed(3) + ';--d:' + i },
          el('i', { class: pos ? 'r' : 'l' })),
        el('span', { class: 'lrow-i' },
          '机构 ' + (has(r.institution_net) ? yi(r.institution_net) : '未取到') +
          ' · 北向 ' + (has(r.northbound_net) ? yi(r.northbound_net) : '未取到') +
          ' · 游资 ' + (has(r.broker_seat_net) ? yi(r.broker_seat_net) : '未取到'))
      ));
    });
    return panel({
      id: 'lhb', span: 4, title: '龙虎榜资金',
      sub: '净买额 · 席位拆解',
      readout: readout(d.lhb, '共 ' + all.length + ' 只 · 取前 ' + recs.length),
      body: [list, el('p', { class: 'panel-note' }, '按买卖净额绝对值排序取前 6。条形自中线向两侧展开：右红为净买入，左绿为净卖出；下方小字为机构 / 北向 / 游资三类席位净额。')]
    });
  }

  function panelReports(d) {
    var SLOTS = [['pre_market', '盘前'], ['open_bell', '早盘'], ['midday', '午盘'], ['close_review', '晚间']];
    var recs = (d.report && d.report.records) || [];
    var avail = SLOTS.filter(function (s) { return recs.some(function (r) { return r.report_type === s[0]; }); });
    var current = state.slot || (avail[0] ? avail[0][0] : 'pre_market');
    var rep = recs.find(function (r) { return r.report_type === current; }) || null;

    var tabs = el('div', { class: 'slots', role: 'tablist' });
    SLOTS.forEach(function (s) {
      var hasIt = recs.some(function (r) { return r.report_type === s[0]; });
      add(tabs, el('button', {
        type: 'button', role: 'tab', 'aria-selected': current === s[0] ? 'true' : 'false', 'data-slot-btn': s[0],
        title: hasIt ? '' : '本期未产出该时段报告',
        onclick: function () { state.slot = s[0]; renderZone(false); }
      }, s[1] + (hasIt ? '' : ' · 无')));
    });

    if (!rep) {
      return panel({
        id: 'reports', span: 7, title: '四时段报告',
        sub: 'markdown 渲染',
        readout: recs.length + ' 份已产出 · ' + SLOTS.length + ' 个时段位',
        ui: false,
        body: [tabs, emptyBox('今日无' + (SLOTS.find(function (s) { return s[0] === current; }) || [, '该时段'])[1] + '报告',
          '本期流水线在 report 实体里只产出 ' + avail.map(function (a) { return a[1]; }).join('、') +
          '，其余时段位没有 record。不是渲染失败，是这一期没有这份稿。')]
      });
    }

    var bodyHtml = rep.body_markdown ? mdToHtml(rep.body_markdown) : null;
    var bodyNodes = [tabs,
      el('div', { class: 'rep-head' },
        el('span', { class: 'rep-title' }, rep.title || '未取到标题'),
        el('span', { class: 'rep-sub' }, rep.subtitle || '')
      )];
    if (bodyHtml) {
      bodyNodes.push(el('div', { class: 'rep-body', html: bodyHtml }));
    } else {
      bodyNodes.push(emptyBox('正文未随 dashboard.json 导出',
        'report 实体只有结构化字段（结论 / 要点 / 主线 / 精选 / 风险），正文 markdown 写在 output/' + d.trade_date + '/*.md，导出时未并入。结构化字段见下方。'));
      // 结论已经在专区抬头说过一遍，这里不重复；只补要点
      if (rep.key_points && rep.key_points.length) {
        bodyNodes.push(el('ul', { class: 'rep-points' }, rep.key_points.map(function (k) { return el('li', {}, k); })));
      }
      if (rep.sectors && rep.sectors.length) {
        bodyNodes.push(el('div', { class: 'rep-secs' }, rep.sectors.map(function (s) {
          return el('div', { class: 'rep-sec' },
            el('span', { class: 'rep-sec-n' }, s.name),
            el('span', { class: 'rep-sec-s n' }, has(s.score) ? String(s.score) : '未取到'),
            el('span', { class: 'rep-sec-d' }, (s.drivers || []).join(' / ') || '无驱动说明')
          );
        })));
      }
    }
    bodyNodes.push(el('div', { class: 'rep-foot' },
      el('span', {}, '要点 ' + ((rep.key_points || []).length) + ' 条'),
      el('span', {}, '数据缺口 ' + ((rep.data_gaps || []).length) + ' 项'),
      el('span', {}, '源引用 ' + ((rep.source_refs || []).length) + ' 批'),
      rep.published_at ? el('span', {}, '发布 ' + hhmm(rep.published_at)) : null,
      rep.data_gaps && rep.data_gaps[0] ? el('span', { class: 'tag-null' }, rep.data_gaps[0].field + ' 不可得') : null
    ));

    return panel({
      id: 'reports', span: 7, title: '四时段报告',
      sub: 'markdown 渲染',
      readout: rep.report_id + ' · v' + rep.version + (rep.published_at ? ' · ' + hhmm(rep.published_at) + ' 发布' : ''),
      ui: false,
      body: bodyNodes
    });
  }

  function panelAudit(d) {
    var rp = mo(d);
    var mode = activeMode(d);
    var quoteCodes = ((d.quote && d.quote.records) || []).map(function (r) { return r.code; });
    var poolCodes = poolRecords(d).map(function (r) { return r.code; });
    var sectorCodes = ((d.fund_flow && d.fund_flow.records) || [])
      .filter(function (r) { return r.flow_type === 'main'; }).map(function (r) { return r.scope_id; });
    var picks = rp.picks || [];
    var sectors = rp.sectors || [];
    var risks = rp.risks || [];
    var refs = rp.source_refs || [];
    var checks = [];

    var miss = picks.filter(function (p) { return quoteCodes.indexOf(p.code) < 0 && poolCodes.indexOf(p.code) < 0; });
    // quote 被截断时，「没命中」不等于「无效」，只能判为无法判定
    var c1ok = miss.length === 0 ? true : (d.meta.quote_truncated ? null : false);
    checks.push(['C1', 'picks 代码可回溯到当日行情或涨停池', c1ok,
      picks.length
        ? (miss.length
          ? (d.meta.quote_truncated
            ? '未命中，但 quote 已截断至 ' + d.meta.quote_records + '/' + d.meta.quote_total + ' 条，无法判定'
            : miss.map(function (p) { return p.name; }).join('、') + ' 未命中')
          : picks.length + ' 只全部命中')
        : '本期无 picks']);

    var badSec = sectors.filter(function (s) { return sectorCodes.indexOf(s.code) < 0; });
    checks.push(['C2', 'sectors 板块码存在于 fund_flow 板块字典', badSec.length === 0,
      sectors.length ? (badSec.length ? badSec.map(function (s) { return s.name; }).join('、') + ' 缺失' : sectors.length + ' 个板块全部在册') : '本期无 sectors']);

    var hit = sectors.filter(function (s) { return (rp.conclusion || '').indexOf(s.name) >= 0; });
    checks.push(['C3', 'conclusion 的板块名与 sectors 有交集', hit.length > 0,
      hit.length ? '命中 ' + hit.map(function (s) { return s.name; }).join('、') : '交集为空']);

    var high = picks.filter(function (p) { return (p.risk_tags || []).indexOf('高位连板') >= 0; });
    var cap = MODE_LIMIT[mode];
    var c4ok = mode === 'defense' ? (picks.length <= 2 && high.length === 0) : picks.length <= cap;
    checks.push(['C4', 'picks 数量与档位约束一致', c4ok,
      MODE_LABEL[mode] + '档上限 ' + (mode === 'defense' ? 2 : cap) + '，现 ' + picks.length + ' 只' + (high.length ? '，含高位连板 ' + high.length + ' 只' : '')]);

    var cross = refs.filter(function (x) { return rp.published_at && String(x.data_as_of) > String(rp.published_at); });
    checks.push(['C5', 'source_refs 不晚于 published_at', cross.length === 0,
      refs.length ? (cross.length ? cross.length + ' 批数据穿越' : '无穿越') : '本期无源引用']);

    var hiRisk = risks.filter(function (r) { return r.level === 'high'; });
    checks.push(['C6', 'risks 至少 1 条 high', hiRisk.length > 0, hiRisk.length + ' 条 high / 共 ' + risks.length + ' 条']);

    checks.push(['C7', 'disclaimer 与模板逐字符一致', (rp.disclaimer || '') === DISC, (rp.disclaimer || '').length + ' 字，逐字符比对']);

    var pass = checks.filter(function (c) { return c[2] === true; }).length;
    var unknown = checks.filter(function (c) { return c[2] === null; }).length;

    var list = el('div', { class: 'chks' });
    checks.forEach(function (c) {
      var cls = c[2] === true ? '' : c[2] === null ? ' na' : ' bad';
      add(list, el('div', { class: 'chk' + cls },
        el('span', { class: 'chk-c' }, c[0]),
        el('span', { class: 'chk-t' }, c[1], el('small', {}, c[3])),
        el('span', { class: 'chk-s' }, c[2] === true ? '通过' : c[2] === null ? '无法判定' : '失败')
      ));
    });

    var srcs;
    var staleList = d.meta.stale_inputs || [];
    if (d.meta.sources && d.meta.sources.length) {
      srcs = el('div', { class: 'srcs' });
      d.meta.sources.forEach(function (s) {
        add(srcs, el('div', { class: 'src' },
          el('span', { class: 'src-d ' + (s.status === 'ok' ? '' : s.status) }),
          el('span', { class: 'src-n', title: s.note || '' }, s.label,
            el('small', {}, s.status === 'ok' ? '正常' : s.status === 'stale' ? '口径受限' : '降级')),
          el('span', { class: 'src-m' }, has(s.latency_ms) ? s.latency_ms + 'ms' : '—')
        ));
      });
    } else {
      srcs = emptyBox('源健康明细未随 dashboard.json 导出',
        staleList.length
          ? '导出里只有 stale_inputs 清单（' + staleList.length + ' 个输入），没有逐源的 status / latency。清单：' + staleList.join('、') + '。'
          : '导出里没有 sources 字段。');
    }

    var gaps = d.meta.data_gaps || [];
    return panel({
      id: 'audit', span: 5, title: '发布前自检',
      sub: '契约 C1—C7 + 数据缺口',
      readout: pass + '/' + checks.length + ' 通过' + (unknown ? ' · ' + unknown + ' 无法判定' : '') + ' · ' + gaps.length + ' 项缺口',
      body: [
        list,
        el('p', { class: 'pt', style: 'font-size:13px;font-weight:500;color:var(--muted);margin-top:2px' }, '源与缺口'),
        srcs,
        gaps.length ? el('div', { class: 'gaps' }, gaps.slice(0, 7).map(function (g) {
          return el('div', { class: 'gap' }, el('span', { class: 'gap-f' }, g.field), el('span', { class: 'gap-r' }, g.reason));
        })) : null,
        el('p', { class: 'panel-note' }, '任何 stale 输入不得进入 conclusion，只能出现在 data_gaps。切档位会实时改变 C4 的结论。')
      ]
    });
  }
  function panelHkIndex(d) {
    var wrap = el('div', { class: 'spark-wrap' });
    var series = d.x_series || null;
    [['HSI', '恒生指数'], ['HSTECH', '恒生科技']].forEach(function (pair) {
      var s = series && series[pair[0]];
      var idxRec = ((d.hk_quote && d.hk_quote.records) || []).find(function (r) { return r.code === pair[0]; });
      var last = s ? s.points[s.points.length - 1] : (idxRec ? idxRec.price_hkd : null);
      var prevClose = s ? s.prev_close : (idxRec ? idxRec.prev_close_hkd : null);
      var c = (has(last) && has(prevClose) && prevClose) ? (last / prevClose - 1) * 100 : null;
      add(wrap, el('div', { class: 'spark' },
        el('div', { class: 'spark-h' },
          el('span', { class: 'spark-n' }, pair[1]),
          el('span', { class: 'spark-c ' + dirClass(c) }, has(c) ? pct(c) : '涨跌未取到')
        ),
        el('span', { class: 'spark-v' }, has(last) ? plain(last, 2) : '未取到'),
        s ? el('div', { html: spark(s, c > 0) })
          : el('div', { class: 'spark-empty' }, '分时未取得（x_series 为空，日内分时源被限流），仅显示最新点位'),
        el('span', { class: 'panel-note' }, has(prevClose) ? ('昨收 ' + plain(prevClose, 2)) : '昨收未取到')
      ));
    });
    return panel({
      id: 'hkidx', span: 7, title: '恒指 / 恒生科技',
      sub: series ? '分时走势条' : '最新点位',
      readout: readout(d.hk_quote, series ? (series.HSI ? series.HSI.points.length : 0) + ' 点采样' : '无分时'),
      body: [wrap, el('p', { class: 'panel-note' }, series
        ? '恒科与恒指的相对强弱按同一时点计算。'
        : '分时序列未接（data_gaps: x_series），走势条按空态渲染，点位与涨跌幅取 hk_quote 快照，不画假曲线。')]
    });
  }
  function panelSouth(d) {
    var so = ((d.fund_flow && d.fund_flow.records) || []).filter(function (r) { return r.flow_type === 'southbound'; })[0];
    if (!so) {
      return panel({
        id: 'south', span: 5, title: '南向资金',
        sub: '港股通合计',
        readout: '未取到',
        body: [emptyBox('南向资金未取到', 'fund_flow 里没有 southbound 记录。')]
      });
    }
    var tops = so.top_active || [];
    var max = tops.length ? Math.max.apply(null, tops.map(function (t) { return Math.abs(t.net_buy || 0); })) : 0;
    var list = el('div', { class: 'blist' });
    tops.forEach(function (t, i) {
      add(list, el('div', { class: 'lrow' },
        el('div', { class: 'lrow-h' },
          el('span', { class: 'lrow-n' }, t.name, el('small', {}, t.code)),
          el('span', { class: 'lrow-v ' + dirClass(t.net_buy) },
            has(t.net_buy) ? (t.net_buy > 0 ? '+' : '') + yi(t.net_buy) + '亿' : '未取到')
        ),
        has(t.net_buy) ? el('span', { class: 'dbar ' + (t.net_buy >= 0 ? 'up' : 'down'), style: '--w:' + (max ? Math.abs(t.net_buy) / max : 0).toFixed(3) + ';--d:' + i },
          el('i', { class: t.net_buy >= 0 ? 'r' : 'l' })) : null
      ));
    });
    return panel({
      id: 'south', span: 5, title: '南向资金',
      sub: '港股通合计',
      readout: readout(d.fund_flow, 'HKD'),
      body: [
        el('div', {},
          el('span', { class: 'big-n' }, has(so.net_amount) ? yi(so.net_amount) : '未取到', el('small', {}, '亿港元 净买入')),
          el('p', { class: 'panel-note' },
            '5 日累计 ' + (has(so.cumulative_net_5d) ? yi(so.cumulative_net_5d) + ' 亿港元' : '未取到') +
            ' · 买卖比 ' + ((has(so.buy_amount) && has(so.sell_amount) && so.sell_amount) ? plain(so.buy_amount / so.sell_amount) : '未取到') +
            ' · 占成交 ' + (has(so.net_ratio) ? plain(so.net_ratio) + '%' : '未取到'))
        ),
        tops.length ? list : el('p', { class: 'panel-note' }, '个股净买入榜未取到（top_active 为 null）。'),
        el('p', { class: 'panel-note' }, so.note ? so.note : '南向口径为港股通合计，单位港元。')
      ]
    });
  }
  function panelAh(d) {
    var rows = ahRows(d);
    if (!rows.length) {
      var note = d.hk_quote && d.hk_quote.x_ah_note ? d.hk_quote.x_ah_note : null;
      return panel({
        id: 'ah', span: 7, title: 'A-H 溢价',
        sub: '同一公司两地价格',
        readout: '0 只可算',
        body: [emptyBox('A-H 溢价今日全部为空',
          'hk_quote 里没有同时带 a_share_code / a_share_price / fx_hkd_cny 的配对记录，溢价率无从计算。' +
          (note ? '口径说明：' + note : '') + ' 缺失即空，不用 0 或估算值填充。')]
      });
    }
    var wrap = el('div', {});
    add(wrap, el('div', { class: 'ah-row ah-head' },
      el('span', {}, '标的'),
      el('span', { style: 'text-align:right' }, 'A 价'),
      el('span', { style: 'text-align:right' }, 'H 价'),
      el('span', { style: 'text-align:right' }, '溢价'),
      el('span', { style: 'text-align:right' }, '分位')
    ));
    rows.sort(function (a, b) { return b.r.ah_premium_pct - a.r.ah_premium_pct; }).forEach(function (x) {
      var r = x.r;
      add(wrap, el('div', { class: 'ah-row ah-r' },
        el('span', { class: 'ah-n' }, r.name, el('small', {}, (r.a_share_code || '—') + ' / ' + r.code)),
        el('span', { class: 'ah-v' }, has(r.a_share_price) ? plain(r.a_share_price) : '未取到'),
        el('span', { class: 'ah-v' }, has(r.price_hkd) ? plain(r.price_hkd) : '未取到'),
        el('span', { class: 'ah-v ' + (r.ah_premium_pct > 0 ? 'up' : 'down') }, pct(r.ah_premium_pct)),
        el('span', { class: 'ah-v mut' }, x.pctl + '%')
      ));
    });
    return panel({
      id: 'ah', span: 7, title: 'A-H 溢价',
      sub: '同一公司两地价格',
      readout: 'fx ' + (rows[0].r.fx_hkd_cny || '未取到') + ' · 同时点对齐',
      body: [wrap, el('p', { class: 'panel-note' }, '溢价 = A ÷ (H × 汇率) − 1。分位为同一时点 ' + rows.length + ' 只标的的横截面排序，非历史分位；三源时间差 > 5 分钟即置空。')]
    });
  }
  function panelAhSignal(d) {
    var rows = ahRows(d).slice().sort(function (a, b) { return b.r.ah_premium_pct - a.r.ah_premium_pct; });
    if (!rows.length) {
      return panel({
        id: 'ahsig', span: 5, title: 'A-H 联动提示',
        sub: '规则卡 · 带观察窗口',
        readout: '未触发',
        body: [emptyBox('今日无 A-H 联动信号',
          'HK-AH-01/02 需要溢价率序列才能判分位与切换，溢价为空时规则不触发——这是规则的正确行为，不是漏算。')]
      });
    }
    var so = ((d.fund_flow && d.fund_flow.records) || []).filter(function (r) { return r.flow_type === 'southbound'; })[0];
    var hst = d.x_series && d.x_series.HSTECH;
    var hstc = hst ? (hst.points[hst.points.length - 1] / hst.prev_close - 1) * 100 : null;

    function sig(id, title, body, metas, cls) {
      return el('div', { class: 'signal-card' },
        el('div', { class: 'signal-h' },
          el('span', { class: 'signal-t' }, title),
          el('span', { class: 'signal-id' }, id)
        ),
        el('p', { class: 'signal-b' }, body),
        el('div', { class: 'signal-m' }, metas.map(function (m) { return el('span', { class: 'chip ' + (cls || '') }, m); }))
      );
    }
    var cards = [];
    var high = rows.filter(function (x) { return x.r.ah_premium_pct > 10; });
    if (high.length) cards.push(sig('HK-AH-01', 'A 溢价高位：' + high.map(function (x) { return x.r.name + ' ' + pct(x.r.ah_premium_pct); }).join('、'),
      'H 侧相对便宜，同公司换仓的赔率在 H 端。', ['观察窗口 T+5', '验证：溢价率收敛 ≥ 3pct'], 'up'));
    var low = rows.filter(function (x) { return x.r.ah_premium_pct < -3; });
    if (low.length) cards.push(sig('HK-AH-02', 'H 溢价：' + low.map(function (x) { return x.r.name + ' ' + pct(x.r.ah_premium_pct); }).join('、'),
      'H 端已贵，A 端折价，南下资金未必继续追高。', ['观察窗口 T+3', '验证：南向个股净买入转负'], 'down'));
    if (!cards.length) {
      cards.push(sig('HK-AH-00', '溢价全部分布在 −3% 至 +10% 之间',
        '没有触发换仓阈值，A-H 联动今日不出方向。', ['观察窗口 T+1', '验证：分位是否越过 ±1σ'], ''));
    }
    cards.push(sig('HK-LINK-01', '三市联动：A 股情绪 + 恒科 ' + (hstc === null ? '未取到' : pct(hstc)) + ' + 南向 ' + (so && has(so.net_amount) ? yi(so.net_amount) + ' 亿' : '未取到'),
      '风险偏好同向抬升时跨市场对冲失效，仓位不宜两头押注。', ['观察窗口 T+1', '验证：恒科与创业板指相关性 > 0.6'], 'pos'));

    return panel({
      id: 'ahsig', span: 5, title: 'A-H 联动提示',
      sub: '规则卡 · 带观察窗口',
      readout: cards.length + ' 张卡 · playbook §2',
      body: cards.concat([el('p', { class: 'panel-note' }, '每张卡都必须能落到可验证的观察窗口与指标，否则不进映射表。')])
    });
  }
  function evDir(d) {
    return d === 'negative' ? ['neg', '利空'] : d === 'positive' ? ['pos', '利好'] : d === 'mixed' ? ['', '双向'] : ['', '中性'];
  }
  var TYPE_LABEL = {
    tariff: '关税', fed_rate: '美联储', energy: '能源', chip_export: '芯片管制',
    defense: '国防', geopolitics: '地缘', biotech: '生物医药', sanction: '制裁',
    election: '选举', regulation: '监管', product: '产品', earnings: '财报',
    capex: '资本开支', other: '其他'
  };
  function typeLabel(k) { return TYPE_LABEL[k] || k; }

  function panelEvents(d) {
    var all = ((d.event && d.event.records) || []).slice()
      .sort(function (a, b) { return String(b.event_time).localeCompare(String(a.event_time)); });
    var shown = all.slice(0, 10);
    var list = el('div', { class: 'events' });
    if (!shown.length) { add(list, emptyBox('今日无事件入库', 'event.records 为空：本期没有抓到可用的事件。')); }
    shown.forEach(function (e) {
      var dc = evDir(e.direction);
      var f = e.intensity_factors || {};
      var facText = [['范围', f.scope_score], ['力度', f.magnitude_score], ['可信', f.credibility_score], ['新颖', f.novelty_score]]
        .map(function (p) { return p[0] + ' ' + (has(p[1]) ? p[1] : '未取到'); }).join(' · ');
      var secs = el('div', { class: 'ev-map' },
        (e.mapped_sectors || []).map(function (s) {
          return el('span', { class: 'ev-sec ' + (s.direction === 'negative' ? 'neg' : s.direction === 'positive' ? 'pos' : ''), title: s.rationale || '' },
            s.sector_name, el('b', {}, has(s.strength) ? String(s.strength) : '—'));
        })
      );
      if (e.mapped_stocks && e.mapped_stocks.length) {
        add(secs, el('span', { class: 'chip ghost' }, '标的 ' + e.mapped_stocks.join(' / ')));
      }
      var dupSummary = (e.summary || '').trim() === (e.title || '').trim();
      add(list, el('article', { class: 'ev' },
        el('div', { class: 'ev-t' },
          el('span', { class: 'ev-time' }, e.event_time ? hhmm(e.event_time) : '未取到'),
          el('span', { class: 'ev-date' }, e.event_time ? mmdd(e.event_time) : '')
        ),
        el('div', { class: 'ev-main' },
          el('div', { class: 'ev-top' },
            el('span', { class: 'chip ' + dc[0] }, dc[1]),
            el('span', { class: 'chip ghost', title: e.event_type }, typeLabel(e.event_type)),
            el('span', { class: 'ev-title', title: e.title }, e.title || '未取到标题')
          ),
          el('div', { class: 'ev-ent' },
            (e.entities || []).slice(0, 3).map(function (x) { return el('span', { class: 'chip ghost' }, x.name); }),
            e.flash_level && e.flash_level !== 'none' ? el('span', { class: 'chip solid' }, e.flash_level) : null,
            e.needs_review ? el('span', { class: 'chip' }, '待复核') : null,
            e.language === 'en' ? el('span', { class: 'chip ghost' }, '原文英文') : null
          ),
          dupSummary ? null : el('p', { class: 'ev-sum' }, e.summary || '未取到摘要'),
          el('div', { class: 'ev-int' },
            el('span', { class: 'ev-int-l' }, '强度'),
            el('span', { class: 'bar ' + (e.direction === 'negative' ? 'neg' : 'pos'), style: '--v:' + ((has(e.intensity) ? e.intensity : 0) / 100).toFixed(2) }, el('i')),
            el('span', { class: 'ev-int-v' }, has(e.intensity) ? String(e.intensity) : '未取到'),
            el('span', { class: 'ev-fac-inline' }, facText)
          ),
          secs
        )
      ));
    });
    return panel({
      id: 'events', span: 8, title: '事件时间流',
      sub: '时间 · 实体 · 方向 · 强度 · 映射',
      readout: readout(d.event, '共 ' + all.length + ' 条 · 取最近 ' + shown.length),
      body: [
        el('div', { class: 'ev-legend' },
          el('span', {}, el('i', { style: 'background:var(--neg)' }), '红 = 利空 / 风险上行'),
          el('span', {}, el('i', { style: 'background:var(--pos)' }), '蓝 = 利好 / 机会'),
          el('span', {}, '强度 = 范围 + 力度 + 可信 + 新颖，四项之和（上限 100）')
        ),
        list,
        all.length > shown.length ? el('p', { class: 'panel-note' }, '共 ' + all.length + ' 条事件，按时间取最近 ' + shown.length + ' 条；完整清单在 output/' + d.trade_date + '/run-log.json 与 event 实体里。') : null
      ]
    });
  }

  function panelEventMatrix(d) {
    var agg = {};
    d.event.records.forEach(function (e) {
      e.mapped_sectors.forEach(function (s) {
        var a = agg[s.sector_name] = agg[s.sector_name] || { pos: 0, neg: 0, sum: 0 };
        a.sum += s.strength * (s.direction === 'positive' ? 1 : -1);
        if (s.direction === 'positive') a.pos++; else a.neg++;
      });
    });
    var rows = Object.keys(agg).map(function (k) { return { k: k, v: agg[k] }; })
      .sort(function (a, b) { return Math.abs(b.v.sum) - Math.abs(a.v.sum); });
    var mx = el('table', { class: 'mx' },
      el('thead', {}, el('tr', {}, el('th', {}, '板块'), el('th', {}, '净强度'), el('th', {}, '正 / 负'))),
      el('tbody', {}, rows.map(function (r) {
        return el('tr', {},
          el('td', {}, r.k),
          el('td', { class: 'm ' + (r.v.sum > 0 ? 'pos' : 'neg') }, (r.v.sum > 0 ? '+' : '') + r.v.sum),
          el('td', {}, el('span', { class: 'pos-dot' }), r.v.pos, ' ', el('span', { class: 'neg-dot' }), r.v.neg)
        );
      }))
    );
    return panel({
      id: 'evmx', span: 4, plain: true, title: '板块净映射',
      sub: '方向加权后相抵',
      readout: rows.length + ' 个板块',
      body: rows.length
        ? [mx, el('p', { class: 'panel-note' }, '净强度 = Σ(方向 × strength)。半导体因「管制升级 → 国产替代」的反向映射，与光伏、汽零的负向形成对冲。')]
        : [emptyBox('今日无板块映射', '没有事件，就没有映射；这不是渲染失败。')]
    });
  }

  function panelEventTypes(d) {
    var by = {};
    d.event.records.forEach(function (e) {
      var t = by[e.event_type] = by[e.event_type] || { n: 0, sum: 0, max: 0 };
      t.n++; t.sum += e.intensity; t.max = Math.max(t.max, e.intensity);
    });
    var rows = Object.keys(by).map(function (k) { return { k: k, v: by[k] }; })
      .sort(function (a, b) { return b.v.max - a.v.max; });
    var list = el('div', { class: 'blist' });
    rows.forEach(function (r, i) {
      add(list, el('div', { class: 'brow', style: 'grid-template-columns:74px minmax(0,1fr) 40px' },
        el('span', { class: 'brow-n', title: r.k }, typeLabel(r.k), el('small', {}, r.v.n + ' 条')),
        el('span', { class: 'brow-track' },
          el('span', { class: 'bar', style: '--v:' + (r.v.max / 100).toFixed(2) + ';--d:' + i }, el('i'))),
        el('span', { class: 'brow-v mut' }, plain(r.v.sum / r.v.n, 0))
      ));
    });
    return panel({
      id: 'evtypes', span: 4, plain: true, title: '事件类型',
      sub: '峰值强度 · 均值',
      readout: rows.length + ' 类',
      body: rows.length
        ? [list, el('p', { class: 'panel-note' }, '条形为该类型的峰值强度，右侧数字是均值。')]
        : [emptyBox('今日无事件类型可归类', 'event.records 为空，类型分布不出内容。')]
    });
  }

  function panelWatch(d) {
    var list = el('div', { class: 'cat' });
    var seen = {};
    var picked = [];
    ((d.event && d.event.records) || []).forEach(function (e) {
      var s = (e.mapped_sectors || [])[0];
      if (!s) return;
      var k = s.sector_name + '|' + e.observation_window && e.observation_window ? s.sector_name + '|' + e.observation_window.horizon : s.sector_name;
      if (seen[k]) return;
      seen[k] = 1;
      picked.push({ e: e, s: s });
    });
    picked.slice(0, 4).forEach(function (x) {
      add(list, el('div', { class: 'cat-i' },
        el('span', { class: 'cat-w' }, (x.e.observation_window && x.e.observation_window.horizon) || '未取到', el('small', {}, x.e.event_type || '')),
        el('div', {},
          el('p', { class: 'cat-t' }, x.s.sector_name + ' · 强度 ' + (has(x.s.strength) ? x.s.strength : '未取到')),
          el('p', { class: 'cat-y' }, (x.e.verification_metrics || []).slice(0, 2).join(' / ') || '无验证指标')
        )
      ));
    });
    if (!picked.length) add(list, emptyBox('观察窗口为空', '没有可映射到板块的事件。'));
    return panel({
      id: 'evwatch', span: 4, plain: true, title: '观察窗口',
      sub: '触发后按 horizon 验证',
      readout: Math.min(4, picked.length) + ' 个窗口 · 已去重',
      body: [list, el('p', { class: 'panel-note' }, '同一板块同一 horizon 只列一次，避免同一事件簇刷屏。每条映射都必须带窗口与验证指标，到期后用指标回填命中或未命中。')]
    });
  }

  /* =======================================================================
     人工智能
     ======================================================================= */
  function heatColor(v) {
    if (v >= 80) return 'rgba(255,74,31,0.40)';
    if (v >= 65) return 'rgba(255,74,31,0.29)';
    if (v >= 50) return 'rgba(255,74,31,0.19)';
    if (v >= 35) return 'rgba(255,74,31,0.11)';
    return 'rgba(255,74,31,0.05)';
  }

  function panelHeat(d) {
    var ai = d.x_ai_theme;
    if (!ai || !ai.layers || !ai.layers.length) {
      return panel({
        id: 'heat', span: 12, title: '主题热力网格',
        sub: '传导层 × 指标',
        readout: '未取到',
        body: [emptyBox('主题热力网格未取到', 'x_ai_theme.layers 为空，画不出网格。')]
      });
    }
    var cols = ai.columns || [];
    var tpl = 'grid-template-columns:150px repeat(' + cols.length + ',minmax(0,1fr))';
    // 列内归一：事件数（个位数）与最高强度（0—100）量纲不同，同一把尺子会让事件数列看不见
    var colMax = cols.map(function (c, i) {
      return Math.max.apply(null, ai.layers.map(function (l) {
        var v = (l.values || [])[i];
        return has(v) ? Math.abs(v) : 0;
      }).concat([1]));
    });
    var grid = el('div', { class: 'heat' });
    add(grid, el('div', { class: 'heat-cols', style: tpl },
      el('span', {}, '层 / 指标'), cols.map(function (c) { return el('span', {}, c); })));
    ai.layers.forEach(function (l) {
      add(grid, el('div', { class: 'heat-row', style: tpl },
        el('span', { class: 'heat-k', title: l.name }, l.name),
        (l.values || []).map(function (v, i) {
          if (!has(v)) return el('span', { class: 'heat-c low', style: 'background:transparent' }, '未取到');
          var ratio = Math.abs(v) / colMax[i];
          var a = 0.05 + ratio * 0.34;
          return el('span', {
            class: 'heat-c' + (ratio < 0.25 ? ' low' : ''),
            style: 'background:rgba(255,74,31,' + a.toFixed(2) + ')',
            title: l.name + ' · ' + cols[i] + ' ' + v
          }, String(v));
        })
      ));
    });
    return panel({
      id: 'heat', span: 12, title: '主题热力网格',
      sub: '传导层 × 指标',
      readout: ai.layers.length + ' 层 × ' + cols.length + ' 指标',
      body: [grid, el('p', { class: 'panel-note' }, (ai.note || '') + ' 每列按该列最大值独立归一（事件数与强度量纲不同），浓度只做列内比较；空层写「未取到」，不填 0。')]
    });
  }
  function panelChain(d) {
    var ai = d.x_ai_theme;
    var chain = el('div', { class: 'hchain', style: 'grid-template-columns:repeat(' + Math.max(1, (ai && ai.chain ? ai.chain.length : 1)) + ', minmax(0, 1fr))' });
    if (!ai || !ai.chain || !ai.chain.length) {
      return panel({
        id: 'chain', span: 12, title: '产业链传导链条',
        sub: '第一棒 → 第四棒',
        readout: '未取到',
        body: [emptyBox('传导链条未取到', 'x_ai_theme.chain 为空。')]
      });
    }
    ai.chain.forEach(function (n) {
      add(chain, el('div', { class: 'hnode' },
        el('p', { class: 'chain-t', title: n.label }, n.label),
        el('p', { class: 'chain-s' }, n.sub),
        n.lag ? el('span', { class: 'chain-lag' }, n.lag) : el('span', { class: 'chain-lag', style: 'visibility:hidden' }, '—'),
        has(n.strength)
          ? el('div', { class: 'chain-bar bar ' + (n.strength >= 70 ? 'up' : ''), style: '--v:' + (n.strength / 100).toFixed(2) }, el('i'))
          : el('p', { class: 'chain-s mut' }, '强度未取到')
      ));
    });
    return panel({
      id: 'chain', span: 12, title: '产业链传导链条',
      sub: '第一棒 → 第四棒 · 时滞在节点之间',
      readout: 'playbook §3.1 · AI-CAPEX-01',
      body: [chain, el('p', { class: 'panel-note' }, '链条按传导顺序排列，节点下方是该层今日的最高事件强度；时滞字段（T+n）本数据集未导出，按空值处理。')]
    });
  }
  function panelCatalyst(d) {
    var ai = d.x_ai_theme;
    var cats = (ai && ai.catalysts) || [];
    var list = el('div', { class: 'cat' });
    if (!cats.length) {
      add(list, emptyBox('催化日历未取到', 'x_ai_theme.catalysts 为空。'));
    }
    cats.forEach(function (c) {
      var hasWhen = !!c.when;
      add(list, el('div', { class: 'cat-i' + (hasWhen ? '' : ' nowhen') },
        hasWhen ? el('span', { class: 'cat-w' }, mmdd(c.when), el('small', {}, hhmm(c.when))) : null,
        el('div', {},
          el('p', { class: 'cat-t', title: c.item }, c.item),
          el('p', { class: 'cat-y' }, (c.why || '') + (hasWhen ? '' : ' · 发生时间未导出'))
        )
      ));
    });
    return panel({
      id: 'catalyst', span: 4, title: '催化日历',
      sub: '事件驱动 · 按强度取前 3',
      readout: cats.length + ' 个节点',
      body: [list, el('p', { class: 'panel-note' }, '本数据集只给事件标题与强度，没有发生时间（catalysts[].when 未导出），因此时序列留空写「时间未取到」，不编时间。')]
    });
  }
  function panelLayerRead(d) {
    var ai = d.x_ai_theme;
    if (!ai || !ai.layers || !ai.layers.length) {
      return panel({
        id: 'layer', span: 8, title: '四层强度',
        sub: '层内均值 · 峰值主题',
        readout: '未取到',
        body: [emptyBox('分层强度未取到', 'x_ai_theme.layers 为空。')]
      });
    }
    var rows = ai.layers.map(function (l) {
      var vals = (l.values || []).filter(function (v) { return has(v); });
      var avg = vals.length ? vals.reduce(function (a, b) { return a + b; }, 0) / vals.length : null;
      var peak = vals.length ? Math.max.apply(null, vals) : null;
      return { name: l.name, avg: avg, peak: peak, ev: l.values && has(l.values[0]) ? l.values[0] : null, dir: l.direction };
    });
    var maxAvg = Math.max.apply(null, rows.map(function (r) { return r.avg || 0; })) || 1;
    var list = el('div', { class: 'blist' });
    rows.forEach(function (r, i) {
      add(list, el('div', { class: 'brow', style: 'grid-template-columns:190px minmax(0,1fr) 56px' },
        el('span', { class: 'brow-n', title: r.name }, r.name,
          el('small', {}, has(r.ev) ? r.ev + ' 条事件' : '事件数未取到')),
        el('span', { class: 'brow-track' },
          has(r.avg) ? el('span', { class: 'bar ' + (r.avg >= 60 ? 'up' : ''), style: '--v:' + (r.avg / 100).toFixed(3) + ';--d:' + i }, el('i'))
            : el('span', { class: 'bar' }, el('i', { style: '--v:0' }))),
        el('span', { class: 'brow-v ' + (has(r.avg) && r.avg >= 60 ? 'up' : 'mut') }, has(r.avg) ? plain(r.avg, 0) : '未取到')
      ));
    });
    var top = rows.slice().sort(function (a, b) { return (b.peak || 0) - (a.peak || 0); })[0];
    return panel({
      id: 'layer', span: 8, title: '分层强度',
      sub: '层内均值 · 峰值强度',
      readout: rows.length + ' 层 · 峰值 ' + (top && has(top.peak) ? top.peak : '未取到'),
      body: [list, el('p', { class: 'panel-note' },
        top ? ('峰值最高的是' + top.name + '（' + (has(top.peak) ? top.peak : '未取到') + '）。') : '' +
        '条形是各层「事件数 × 最高强度」的均值，缺失层写「未取到」，不填 0。')]
    });
  }
  function panelMainFlow(d) {
    var all = ((d.fund_flow && d.fund_flow.records) || []).filter(function (r) { return r.flow_type === 'main'; })
      .sort(function (a, b) { return b.net_amount - a.net_amount; });
    var recs = all.slice(0, 12);
    var max = recs.length ? Math.max.apply(null, recs.map(function (r) { return Math.abs(r.net_amount); })) : 0;
    var list = el('div', { class: 'blist' });
    if (!recs.length) { add(list, emptyBox('板块资金未取到', 'fund_flow 里没有 scope=sector 的 main 记录。')); }
    recs.forEach(function (r, i) {
      add(list, el('div', { class: 'brow', style: 'grid-template-columns:128px minmax(0,1fr) 72px' },
        el('span', { class: 'brow-n', title: r.scope_name }, r.scope_name,
          el('small', {}, '净占比 ' + (has(r.net_ratio) ? plain(r.net_ratio) + '%' : '未取到'))),
        el('span', { class: 'brow-track' },
          el('span', { class: 'dbar ' + (r.net_amount >= 0 ? 'up' : 'down'), style: '--w:' + (max ? Math.abs(r.net_amount) / max : 0).toFixed(3) + ';--d:' + i },
            el('i', { class: r.net_amount >= 0 ? 'r' : 'l' })),
          el('span', { class: 'brow-i' }, '5 日 ' + (has(r.cumulative_net_5d) ? (r.cumulative_net_5d >= 0 ? '+' : '') + yi(r.cumulative_net_5d) + ' 亿' : '未取到'))
        ),
        el('span', { class: 'brow-v ' + dirClass(r.net_amount) }, (r.net_amount > 0 ? '+' : '') + yi(r.net_amount) + '亿')
      ));
    });
    return panel({
      id: 'mainflow', span: 7, title: '主力净流入排行',
      sub: '板块级 · 盘中累计',
      readout: readout(d.fund_flow, '板块池 ' + all.length + ' 个 · 取前 ' + recs.length),
      body: [list]
    });
  }

  function panelNorth(d) {
    var nbs = ((d.fund_flow && d.fund_flow.records) || []).filter(function (r) { return r.flow_type === 'northbound'; });
    var sb = ((d.fund_flow && d.fund_flow.records) || []).filter(function (r) { return r.flow_type === 'southbound'; })
      .sort(function (a, b) { return (b.scope_id === 'southbound_total' ? 1 : 0) - (a.scope_id === 'southbound_total' ? 1 : 0); })[0];
    var nb = nbs[0];

    var northBlock = el('div', { class: 'flow-half' },
      el('p', { class: 'flow-h' }, '北向 · 陆股通合计', el('span', { class: 'flow-tag' }, '日频')),
      el('div', { style: 'display:flex;align-items:baseline;gap:10px;flex-wrap:wrap' },
        el('span', { class: 'na' }, '净买入不可得'),
        nbs.length ? el('span', { class: 'chip' }, nbs.map(function (x) { return x.scope_name; }).join(' / ')) : null
      ),
      el('p', { class: 'panel-note' }, nb && nb.note ? nb.note : '北向实时净买入自 2024-08-19 起停止披露。'),
      el('div', { style: 'display:flex;align-items:baseline;gap:10px;flex-wrap:wrap' },
        el('span', { class: 'big-n', style: nb && has(nb.turnover_amount) ? '' : 'color:var(--muted)' },
          nb && has(nb.turnover_amount) ? yi(nb.turnover_amount, 0) : '未取到',
          el('small', {}, '亿元 成交额'))
      ),
      !!(nb && nb.top_active && nb.top_active.length)
        ? el('div', { class: 'blist' }, nb.top_active.slice(0, 3).map(function (t) {
          return el('div', { class: 'brow', style: 'grid-template-columns:minmax(0,1fr) 62px' },
            el('span', { class: 'brow-n' }, t.name),
            el('span', { class: 'brow-v mut' }, has(t.turnover_amount) ? yi(t.turnover_amount) + '亿' : '未取到')
          );
        }))
        : el('p', { class: 'panel-note' }, '十大活跃股未取到（top_active 为 null）。')
    );

    var southBlock = el('div', { class: 'flow-half' },
      el('p', { class: 'flow-h' }, '南向 · 港股通合计', el('span', { class: 'flow-tag' }, 'HKD')),
      sb ? el('div', { style: 'display:flex;align-items:baseline;gap:10px;flex-wrap:wrap' },
        el('span', { class: 'big-n' }, yi(sb.net_amount), el('small', {}, '亿港元 净买入')),
        has(sb.cumulative_net_5d) ? el('span', { class: 'chip up' }, '5 日 +' + yi(sb.cumulative_net_5d) + ' 亿') : el('span', { class: 'chip ghost' }, '5 日累计未取到')
      ) : emptyBox('南向未取到', 'fund_flow 里没有 southbound 记录。'),
      sb ? el('dl', { class: 'kv' },
        el('dt', {}, '买卖比'),
        el('dd', {}, (has(sb.buy_amount) && has(sb.sell_amount) && sb.sell_amount) ? plain(sb.buy_amount / sb.sell_amount) : '未取到'),
        el('dt', {}, '占成交'),
        el('dd', {}, has(sb.net_ratio) ? plain(sb.net_ratio) + '%' : '未取到')
      ) : null,
      el('p', { class: 'panel-note' }, '南向可实时取数（net_buy_available = true），口径与北向不同，不能合并成「南北向合计」。')
    );

    return panel({
      id: 'north', span: 5, plain: true, title: '北向 / 南向',
      sub: '两条口径不可合并',
      readout: readout(d.fund_flow, '北向 ' + (nb && nb.data_granularity ? nb.data_granularity : '日频') + ' · 南向实时'),
      body: [el('div', { class: 'flow-pair' }, northBlock, southBlock)]
    });
  }

  function panelMargin(d) {
    var mg = ((d.fund_flow && d.fund_flow.records) || []).find(function (r) { return r.flow_type === 'margin'; });
    if (!mg) {
      return panel({
        id: 'margin', span: 5, plain: true, title: '两融',
        sub: 'T+1 披露',
        readout: '未取到',
        body: [emptyBox('两融未取到',
          'fund_flow 里没有 margin 记录：两融报表在数据层被判定为不可用（见 data-sources.md），当前按缺失处理，不填 0。')]
      });
    }
    return panel({
      id: 'margin', span: 5, plain: true, title: '两融',
      sub: 'T+1 披露',
      readout: readout(d.fund_flow, 'T-1 数据'),
      body: [
        el('div', {}, el('span', { class: 'big-n' }, has(mg.margin_balance) ? yi(mg.margin_balance, 0) : '未取到', el('small', {}, '亿元 融资余额'))),
        el('dl', { class: 'kv' },
          el('dt', {}, '融资买入'),
          el('dd', {}, has(mg.margin_buy_amount) ? yi(mg.margin_buy_amount, 0) + ' 亿' : '未取到'),
          el('dt', {}, '买入占成交'),
          el('dd', {}, has(mg.margin_buy_ratio) ? plain(mg.margin_buy_ratio) + '%' : '未取到'),
          el('dt', {}, '融券余额'),
          el('dd', {}, has(mg.short_balance) ? yi(mg.short_balance) + ' 亿' : '未取到')
        ),
        el('p', { class: 'panel-note' }, (mg.note || '') + '融资买入占比是情绪温度的第二分量，权重 0.25。')
      ]
    });
  }

  function panelHeatMap(d) {
    var all = ((d.fund_flow && d.fund_flow.records) || []).filter(function (r) { return r.flow_type === 'main'; })
      .sort(function (a, b) { return b.net_amount - a.net_amount; });
    var recs = all.slice(0, 12);
    var cols = ['主力净额', '5 日累计', '净占比', '涨停家数'];
    if (!recs.length) {
      return panel({
        id: 'heatmap', span: 12, title: '板块资金热图',
        sub: '板块 × 四项资金指标',
        readout: '0 板块',
        body: [emptyBox('板块资金热图未取到', 'fund_flow 里没有 scope=sector 的 main 记录，热图画不出来。')]
      });
    }
    // 整列为空的口径直接撤掉，改在注里说明——比让 24 个格子都写「未取到」诚实，也更可读
    var valOf = [
      function (r) { return r.net_amount; },
      function (r) { return r.cumulative_net_5d; },
      function (r) { return r.net_ratio; },
      function (r) { return r.limit_up_count; }
    ];
    var keep = valOf.map(function (f, i) { return recs.some(function (r) { return has(f(r)); }) ? i : -1; })
      .filter(function (i) { return i >= 0; });
    var dropped = valOf.map(function (f, i) { return recs.some(function (r) { return has(f(r)); }) ? null : cols[i]; })
      .filter(Boolean);
    var shownCols = keep.map(function (i) { return cols[i]; });
    var norms = {
      0: Math.max.apply(null, recs.map(function (r) { return Math.abs(r.net_amount); })),
      1: Math.max.apply(null, recs.map(function (r) { return Math.abs(r.cumulative_net_5d || 0); })) || 1,
      2: Math.max.apply(null, recs.map(function (r) { return Math.abs(r.net_ratio || 0); })) || 1,
      3: Math.max.apply(null, recs.map(function (r) { return r.limit_up_count || 0; })) || 1
    };
    var grid = el('div', { class: 'heat' });
    add(grid, el('div', { class: 'heat-cols', style: 'grid-template-columns:120px repeat(' + keep.length + ',minmax(0,1fr))' },
      el('span', {}, '板块 / 指标'), shownCols.map(function (c) { return el('span', {}, c); })));
    recs.forEach(function (r) {
      add(grid, el('div', { class: 'heat-row', style: 'grid-template-columns:120px repeat(' + keep.length + ',minmax(0,1fr))' },
        el('span', { class: 'heat-k', title: r.scope_name }, r.scope_name),
        keep.map(function (i) {
          var v = valOf[i](r);
          if (!has(v)) return el('span', { class: 'heat-c low', style: 'background:transparent' }, '未取到');
          var ratio = Math.abs(v) / norms[i];
          var neg = v < 0;
          var a = 0.05 + ratio * 0.42;
          return el('span', {
            class: 'heat-c' + (ratio < 0.2 ? ' low' : ''),
            style: 'background:' + (neg ? 'rgba(67,160,126,' : 'rgba(255,74,31,') + a.toFixed(2) + ')',
            title: r.scope_name + ' ' + cols[i]
          }, i === 3 ? String(v) : (i === 2 ? plain(v) + '%' : yi(v)));
        })
      ));
    });
    return panel({
      id: 'heatmap', span: 12, title: '板块资金热图',
      sub: '板块 × 资金指标',
      readout: '红 = 净流入 / 绿 = 净流出 · 取前 ' + recs.length + '/' + all.length + (dropped.length ? ' · 撤 ' + dropped.length + ' 列' : ''),
      body: [grid, el('p', { class: 'panel-note' },
        '行是板块、列是口径，格内数字为单位亿元（涨停家数为家数）。' +
        (dropped.length ? dropped.join('、') + ' 四个口径本轮整列为空，已整列撤掉（不是 0，是未取到）。' : '') +
        '浓度按列独立归一，跨列不可比、列内可比；个别缺失格仍写「未取到」。')]
    });
  }

  function panelSignal(d) {
    var sg = signal(d);
    var mode = activeMode(d);
    var parts = [
      ['主力 5 日', sg.components.main_net_5d, 0.35],
      ['两融占比', sg.components.margin_ratio, 0.25],
      ['南向', sg.components.southbound, 0.20],
      ['涨停结构', sg.components.limit_up_structure, 0.20]
    ];
    var rows = el('div', {});
    parts.forEach(function (p, i) {
      var ok = has(p[1]);
      add(rows, el('div', { class: 'comp' + (ok ? '' : ' na'), style: 'grid-template-columns:64px minmax(0,1fr) 52px 40px' },
        el('span', { class: 'comp-l' }, p[0]),
        el('span', { class: 'bar accent', style: '--v:' + (ok ? (p[1] / 100).toFixed(2) : 0) + ';--d:' + i }, el('i')),
        el('span', { class: 'comp-v' }, ok ? String(Math.round(p[1])) : '未取到'),
        el('span', { class: 'comp-v mut' }, ok ? '+' + (p[1] * p[2]).toFixed(1) : '—')
      ));
    });
    return panel({
      id: 'signal', span: 5, plain: true, title: '择时信号',
      sub: '温度与档位',
      readout: 'FLOW-01 · 有效分量 ' + (sg.components_used != null ? sg.components_used : '?') + '/' + (sg.components_total || 4),
      body: [
        el('div', { style: 'display:flex;align-items:baseline;gap:8px' },
          el('span', { class: 'thermo-v', style: 'font-size:1.75rem' }, plain(sg.temperature, 1)),
          el('span', { class: 'chip solid' }, MODE_LABEL[mode] + '档'),
          sg.low_confidence ? el('span', { class: 'chip' }, sg.low_confidence_label || '低置信') : null
        ),
        rows,
        el('p', { class: 'verdict' }, thermoVerdict(sg, mode)),
        el('p', { class: 'panel-note' }, '末列为该分量的加权贡献分。缺失分量按剩余权重归一化，不填 50；四列相加即温度。')
      ]
    });
  }
  var BUILD = {
    a_share: function (d) {
      return [panelIndices(d), panelThermo(d), panelLadder(d), panelPicks(d), panelLhb(d), panelReports(d), panelAudit(d)];
    },
    hk_stock: function (d) {
      return [panelHkIndex(d), panelSouth(d), panelAh(d), panelAhSignal(d)];
    },
    trump: function (d) {
      return [
        panelEvents(d),
        el('div', { class: 'col span-4' }, panelEventMatrix(d), panelEventTypes(d), panelWatch(d))
      ];
    },
    ai: function (d) {
      return [panelHeat(d), panelChain(d), panelCatalyst(d), panelLayerRead(d)];
    },    money_flow: function (d) {
      return [
        panelMainFlow(d),
        el('div', { class: 'col span-5' }, panelNorth(d), panelMargin(d), panelSignal(d)),
        panelHeatMap(d)
      ];
    }
  };

  function renderZone(anim) {
    state.anim = anim !== false;
    pi = 0;
    var host = document.querySelector('.zone[data-zone="' + state.zone + '"]');
    host.innerHTML = '';
    (BUILD[state.zone] || BUILD.a_share)(day).forEach(function (p) { host.appendChild(p); });
    state.anim = true;
  }

  function renderAll() {
    day = loadDay(state.date);
    if (!day) { renderEmpty(); return; }
    renderHead(day);
    document.querySelectorAll('.zone').forEach(function (z) {
      z.hidden = z.getAttribute('data-zone') !== state.zone;
      if (!z.hidden) { renderZone(true); }
      else z.innerHTML = '';
    });
    document.querySelectorAll('[data-zone-link]').forEach(function (a) {
      if (a.getAttribute('data-zone-link') === state.zone) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
    renderStatus();
    renderClock();
  }

  function renderStatus() {
    document.getElementById('st-date').textContent = day.trade_date || '未取到';
    document.getElementById('st-asof').textContent = day.meta.data_as_of ? day.meta.data_as_of.slice(11, 19) : '未取到';
    var link = document.getElementById('st-link');
    var t = document.getElementById('st-link-t');
    var dot = link.querySelector('.dot');
    if (day.meta.offline) {
      // 合规要求：离线自检必须写明「不可对外」，且与在线/离线在颜色上区分
      t.textContent = day.meta.session_label || '离线自检（不可对外）';
      t.className = 'warn-t';
      dot.className = 'dot warn';
      link.setAttribute('data-state', 'offline_check');
    } else if (day.meta.online) {
      var srcs = day.meta.sources || [];
      var ok = srcs.filter(function (s) { return s.status === 'ok'; }).length;
      t.textContent = '在线' + (srcs.length ? ' · ' + ok + '/' + srcs.length : '');
      t.className = '';
      dot.className = 'dot on';
      link.setAttribute('data-state', 'online');
    } else {
      t.textContent = '离线（未标注自检）';
      t.className = 'mut';
      dot.className = 'dot off';
      link.setAttribute('data-state', 'offline');
    }
    document.getElementById('rail-schema').textContent = 'contract ' + day.meta.schema_version;
    document.getElementById('refreshBtn').disabled = false;
  }

  var clockTimer = null;
  var countdown = 0;

  function renderClock() {
    var slot = day.meta.session;
    var order = ['pre_market', 'open_bell', 'midday', 'close_review'];
    var idx = order.indexOf(slot);
    document.querySelectorAll('.clock li[data-slot]').forEach(function (li) {
      var i = order.indexOf(li.getAttribute('data-slot'));
      if (i === idx) li.setAttribute('aria-current', 'step');
      else li.removeAttribute('aria-current');
      li.setAttribute('data-done', i < idx ? '1' : '0');
    });
    var now = document.getElementById('clockNow');
    now.textContent = day.meta.session_label || (idx >= 0 ? day.meta.session : '时段未标注');
    var clock = document.getElementById('clock');
    clock.setAttribute('data-offline', day.meta.offline ? '1' : '0');
    // 离线时「当前时段」这四个字无意义，直接让合规措辞占满
    var trail = clock.querySelector('.clock-now span');
    if (trail) trail.textContent = day.meta.offline ? '合规标记' : '当前时段';
  }

  // 没有可用快照时，不留白：说明原因与怎么修
  function renderEmpty() {
    var head = document.getElementById('zoneHead');
    head.innerHTML = '';
    add(head, el('div', { class: 'zh-top' }, el('h1', {}, 'YF 百晓生', el('em', {}, '数据未装载'))));
    add(head, el('p', { class: 'zone-claim' }, '当前没有可用的交易日快照。'));
    add(head, el('p', { class: 'zone-lede' },
      '页面按 data/manifest.js 里的日期清单读取 data/day-<date>.js（或 dashboard.json）。' +
      '清单为空、日期对不上、或文件未随页面一起加载时会出现这一屏——不是渲染失败，是没数据可渲染。'));
    document.querySelectorAll('.zone').forEach(function (z) { z.innerHTML = ''; });
    document.querySelector('.zone[data-zone="a_share"]').hidden = false;
    var s = document.getElementById('st-date');
    if (s) s.textContent = '未取到';
    var t = document.getElementById('st-link-t');
    if (t) { t.textContent = '无快照'; t.className = 'mut'; }
    var dot = document.querySelector('#st-link .dot');
    if (dot) dot.className = 'dot off';
  }

  function tick() {
    countdown -= 1;
    if (countdown <= 0) countdown = day ? day.meta.refresh_seconds : 60;
    document.getElementById('st-count').textContent = countdown < 10 ? '0' + countdown : String(countdown);
  }

  /* ---------------- 交互绑定 ---------------- */
  function bind() {
    var sel = document.getElementById('dateSel');
    MANIFEST.trade_dates.slice().sort().reverse().forEach(function (dt) {
      var o = document.createElement('option');
      o.value = dt;
      o.textContent = dt;
      if (dt === state.date) o.selected = true;
      sel.appendChild(o);
    });
    sel.addEventListener('change', function () {
      state.date = sel.value;
      state.mode = null;
      state.slot = null;
      renderAll();
      countdown = day.meta.refresh_seconds;
    });

    document.getElementById('refreshBtn').addEventListener('click', function () {
      this.disabled = true;
      var self = this;
      var label = self.lastChild;
      var old = label.textContent;
      label.textContent = '读取快照…';
      setTimeout(function () {
        renderAll();
        countdown = day.meta.refresh_seconds;
        label.textContent = old;
        self.disabled = false;
      }, 420);
    });

    document.querySelectorAll('[data-zone-link]').forEach(function (a) {
      a.addEventListener('click', function (ev) {
        ev.preventDefault();
        var z = a.getAttribute('data-zone-link');
        if (z === state.zone) return;
        state.zone = z;
        state.mode = null;
        state.slot = null;
        renderAll();
      });
    });

    if (location.hash && ZONE_META[location.hash.slice(1)]) {
      state.zone = location.hash.slice(1);
    }
  }

  /* ---------------- 启动 ---------------- */
  function boot() {
    if (!Object.keys(DATA).length) {
      document.querySelectorAll('.zone').forEach(function (z) {
        z.innerHTML = '<p class="panel-note">未找到快照数据：请确认 data/manifest.js 与 data/day-*.js 已随页面一起加载。</p>';
      });
      return;
    }
    bind();
    countdown = DATA[state.date].meta.refresh_seconds;
    renderAll();
    if (clockTimer) clearInterval(clockTimer);
    clockTimer = setInterval(tick, 1000);
    tick();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
