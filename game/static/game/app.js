(() => {
  const palette = ['#2563eb','#16a34a','#ea580c','#9333ea','#0891b2','#be123c','#a16207','#475569','#db2777','#0f766e'];
  let chartMode = 'net';
  let openHistoryHand = null;
  const number = new Intl.NumberFormat('en-US');
  let chartObserver = null;
  let observedPlot = null;
  let chartFrame = 0;
  let lastSize = '';
  function observeChart() {
    const plot = document.getElementById('progress-chart');
    if (observedPlot === plot) return;
    if (chartObserver) chartObserver.disconnect();
    if (chartFrame) cancelAnimationFrame(chartFrame);
    chartFrame = 0;
    observedPlot = plot;
    lastSize = '';
    if (!plot || !window.ResizeObserver) return;
    chartObserver = new ResizeObserver(() => {
      const size = `${plot.clientWidth}x${plot.clientHeight}`;
      if (size === lastSize || chartFrame) return;
      chartFrame = requestAnimationFrame(() => {
        chartFrame = 0;
        if (plot.isConnected) renderChart();
      });
    });
    chartObserver.observe(plot);
  }

  function renderChart() {
    const plot = document.getElementById('progress-chart');
    const source = document.getElementById('chart-data');

    if (!plot || !source) return;

    if (!window.Plotly) {
      plot.textContent = 'Plotly could not load. Check your local static files.';
      return;
    }

    document.querySelectorAll('input[name="chart-mode"]').forEach(radio => {
      radio.checked = radio.value === chartMode;
    });

    const players = JSON.parse(source.textContent);
    const width = plot.clientWidth;
    const height = plot.clientHeight;
    if (!width || !height) return;
    lastSize = `${width}x${height}`;
    const traces = [];

    // Stable colors by first appearance in history, unaffected by seating changes.
    const safe = s => String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');

    for (const p of players) {
      const color = palette[p.color_index % palette.length];
      const name = safe(p.name);
      const points = p.points;

      traces.push({
        type: 'scatter',
        mode: 'lines+markers',
        name,
        legendgroup: String(p.id),
        x: points.map(e => e.x),
        y: points.map(e => e[chartMode]),
        line: {
          color,
          width: 3,
          dash: p.active ? 'solid' : 'dot'
        },
        marker: {
          size: 4
        },
        opacity: p.active ? 1 : .45,
        hovertemplate: name + ': %{y:,.0f}<extra></extra>'
      });

      const buys = points.filter(e => e.buyin);

      if (buys.length) {
        traces.push({
          type: 'scatter',
          mode: 'markers',
          name: name + ' buy-in',
          legendgroup: String(p.id),
          showlegend: false,
          x: buys.map(e => e.x),
          y: buys.map(e => e[chartMode]),
          customdata: buys.map(e => e.amount),
          marker: {
            color: color,
            size: 9,
            line: {
              color: '#fff',
              width: 1
            }
          },
          hoverlabel: {
            bgcolor: color,
            font: {color: '#fff'},
            align: 'left'
          },
          hovertemplate: name + ': %{y:,.0f}<br>Buy-in %{customdata:,.0f}<extra></extra>'
        });
      }
    }

    // Persistent endpoint labels. Separate labels vertically when results overlap.
    const endpoints = players.filter(p => p.points.length).map(p => {
      const last = p.points[p.points.length - 1];
      return {
        id: String(p.id),
        x: last.x,
        y: last[chartMode],
        name: p.name,
        color: palette[p.color_index % palette.length],
        label: safe(p.name) + ': ' + number.format(last[chartMode])
      };
    });

    const chartHeight = height;
    const leftMargin = 60;
    // Reserve only the space needed for endpoint labels, not for the legend.
    const measure = document.createElement('canvas').getContext('2d');
    if (measure) measure.font = '12px system-ui, sans-serif';
    const maxLabelWidth = Math.max(0, ...endpoints.map(e =>
      measure ? measure.measureText(e.name + ': ' + number.format(e.y)).width
              : (e.name.length + 2 + number.format(e.y).length) * 7.5
    ));
    const rightMargin = Math.min(Math.max(24, Math.ceil(maxLabelWidth) + 16), Math.max(24, Math.floor(width * .42)));

    let xRange, yRange;

    if (endpoints.length) {
      const allPoints = players.flatMap(p => p.points);
      const minY = Math.min(...allPoints.map(e => e[chartMode]));
      const maxY = Math.max(...allPoints.map(e => e[chartMode]));
      const span = Math.max(maxY - minY, 1000);
      const padding = span * 0.10;
      yRange = [minY - padding, maxY + padding];
      const minX = Math.min(0, ...allPoints.map(e => e.x));
      const maxX = Math.max(0, ...allPoints.map(e => e.x));
      const xPad = Math.max(1, maxX - minX) * 0.04;
      xRange = [minX - xPad, maxX + xPad];

      // Approximate pixel separation using the fixed chart height.
      const plotHeight = Math.max(1, chartHeight - 42);
      const pixelGap = Math.min(22, plotHeight / Math.max(1, endpoints.length + 1));
      const gap = (yRange[1] - yRange[0]) * pixelGap / plotHeight;
      const lower = yRange[0] + gap / 2;
      const upper = yRange[1] - gap / 2;
      endpoints.sort((a, b) => a.y - b.y);

      let previous = lower - gap;
      for (const e of endpoints) {
        e.labelY = Math.max(e.y, previous + gap, lower);
        previous = e.labelY;
      }

      // Push labels back inside the upper edge if necessary.
      let next = upper + gap;
      for (let i = endpoints.length - 1; i >= 0; i--) {
        const e = endpoints[i];
        e.labelY = Math.min(e.labelY, next - gap, upper);
        next = e.labelY;
      }

      for (const e of endpoints) {
        traces.push({
          type: 'scatter',
          mode: 'lines+text',
          legendgroup: e.id,
          showlegend: false,
          x: [e.x, e.x + xPad * 0.5],
          y: [e.y, e.labelY],
          text: ['', e.label],
          textposition: 'middle right',
          textfont: {color: e.color, size: 12},
          line: {color: e.color, width: 1},
          cliponaxis: false,
          hoverinfo: 'skip'
        });
      }
    }

    Plotly.react(plot, traces, {
      autosize: false,
      width,
      height: chartHeight,

      margin: {
        l: leftMargin,
        r: rightMargin,
        t: 10,
        b: 32,
        autoexpand: false
      },

      font: {
        family: 'system-ui, sans-serif',
        color: '#475569',
        size: 12
      },

      paper_bgcolor: '#fff',
      plot_bgcolor: '#fff',

      xaxis: {
        dtick: Math.max(
          1,
          Math.ceil(
            Math.max(0, ...players.flatMap(p => p.points.map(e => e.x))) / 12
          )
        ),
        rangemode: 'tozero',
        ...(xRange ? {range: xRange} : {}),
        gridcolor: '#f1f5f9',
        fixedrange: true
      },

      yaxis: {
        tickformat: ',d',
        ...(yRange ? {range: yRange} : {}),
        gridcolor: '#e2e8f0',
        zerolinecolor: '#94a3b8',
        fixedrange: true
      },

      showlegend: false,

      hovermode: 'closest',

      annotations: traces.length ? [] : [{
        text: 'Add players to begin tracking',
        xref: 'paper',
        yref: 'paper',
        x: .5,
        y: .5,
        showarrow: false
      }]

    }, {
      responsive: false,
      displayModeBar: false,
      displaylogo: false,
      scrollZoom: false,
      doubleClick: false
    });
  }

  function init() {
    if (window.htmx) {
      htmx.config.scrollIntoViewOnBoost = false;
      htmx.config.reportValidityOfForms = true;
    }

    document.querySelectorAll('[data-chips]').forEach(el => {
      if (el.dataset.formatted) return;

      const n = Number(el.textContent.trim());

      if (Number.isFinite(n)) {
        el.textContent =
          (el.hasAttribute('data-signed') && n > 0 ? '+' : '') +
          number.format(n);

        el.dataset.formatted = '1';
      }
    });

    const list = document.getElementById('player-list');

    if (
      list &&
      list.dataset.sortable === 'true' &&
      window.Sortable &&
      !list._sortable
    ) {
      list._sortable = Sortable.create(list, {
        handle: '.drag-handle',
        draggable: '[data-player-id]',
        animation: 150,
        ghostClass: 'sortable-ghost',

        onEnd: e => {
          if (e.oldIndex === e.newIndex) return;

          const form = document.getElementById('reorder-form');

          form.elements.order.value = [
            ...list.querySelectorAll('[data-player-id]')
          ].map(el => el.dataset.playerId).join(',');

          form.requestSubmit();
        }
      });
    }

    const history = document.getElementById('action-history');
    if (history && history.dataset.hand === openHistoryHand) history.open = true;
    openHistoryHand = null;

    observeChart();
    renderChart();
  }

  document.addEventListener('click', event => {
    const deleteToggle = event.target.closest('[data-session-delete-toggle]');
    const deleteCancel = event.target.closest('[data-session-delete-cancel]');
    if (deleteToggle || deleteCancel) {
      const panel = document.getElementById('session-delete-confirmation');
      const toggle = document.getElementById('session-delete-toggle');
      if (panel && toggle) {
        panel.hidden = deleteCancel ? true : !panel.hidden;
        toggle.setAttribute('aria-expanded', String(!panel.hidden));
        if (deleteCancel) toggle.focus();
      }
      return;
    }
    const edit = event.target.closest('[data-edit-action]');
    if (edit) {
      const editor = document.getElementById('action-editor-' + edit.dataset.editAction);
      if (editor) {
        const history = editor.closest('#action-history');
        if (history) history.open = true;
        editor.open = true;
        editor.scrollIntoView({block: 'nearest', behavior: 'smooth'});
        const field = editor.querySelector('select[name="kind"]');
        if (field) field.focus({preventScroll: true});
      }
      return;
    }
    const btn = event.target.closest('[data-max]');

    if (btn) {
      const field = btn.closest('form').elements.amount;
      field.value = btn.dataset.max;
      field.focus();
    }
  });

  document.addEventListener('change', event => {
    if (event.target.matches('input[name="chart-mode"]') && event.target.checked) {
      chartMode = event.target.value;
      renderChart();
    }
  });

  document.addEventListener('DOMContentLoaded', init);

  document.addEventListener('htmx:beforeCleanupElement', event => {
    const el = event.detail.elt;

    if (el.id === 'progress-chart') {
      if (chartObserver) chartObserver.disconnect();
      if (chartFrame) cancelAnimationFrame(chartFrame);
      chartFrame = 0;
      observedPlot = null;
      lastSize = '';
      if (window.Plotly) Plotly.purge(el);
    }

    if (el._sortable) {
      el._sortable.destroy();
      delete el._sortable;
    }
  });

  document.addEventListener('htmx:beforeSwap', event => {
    if (event.detail.target?.id !== 'workspace' || !event.detail.shouldSwap) return;
    const history = document.getElementById('action-history');
    openHistoryHand = history?.open ? history.dataset.hand : null;
  });

  document.addEventListener('htmx:afterSettle', init);

  document.addEventListener('htmx:responseError', () =>
    alert('Request failed. Refresh the page before retrying.')
  );

  document.addEventListener('htmx:sendError', () =>
    alert('Local server not reachable. Refresh after reconnecting.')
  );
})();
