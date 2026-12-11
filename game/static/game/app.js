
(() => {
  const palette = ['#2563eb','#16a34a','#ea580c','#9333ea','#0891b2','#be123c','#a16207','#475569','#db2777','#0f766e'];
  let chartMode = 'net';
  const number = new Intl.NumberFormat('en-US');

  function renderChart() {
    const plot = document.getElementById('progress-chart');
    const source = document.getElementById('chart-data');

    if (!plot || !source) return;

    if (!window.Plotly) {
      plot.textContent = 'Plotly could not load. Check your local static files.';
      return;
    }

    const select = document.getElementById('chart-mode');
    select.value = chartMode;

    const players = JSON.parse(source.textContent);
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

    Plotly.react(plot, traces, {
      autosize: true,
      height: 420,

      margin: {
        l: 66,
        r: 12,
        t: 15,
        b: 65
      },

      font: {
        family: 'system-ui, sans-serif',
        color: '#475569',
        size: 12
      },

      paper_bgcolor: '#fff',
      plot_bgcolor: '#fff',

      xaxis: {
        title: {
          text: 'Completed hands'
        },
        dtick: Math.max(
          1,
          Math.ceil(
            Math.max(0, ...players.flatMap(p => p.points.map(e => e.x))) / 12
          )
        ),
        rangemode: 'tozero',
        gridcolor: '#f1f5f9',
        fixedrange: true
      },

      yaxis: {
        title: {
          text: chartMode === 'net' ? 'Net chips' : 'Chip balance'
        },
        tickformat: ',d',
        gridcolor: '#e2e8f0',
        zerolinecolor: '#94a3b8',
        fixedrange: true
      },

      legend: {
        orientation: 'h',
        y: -.2
      },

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
      responsive: true,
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

    renderChart();
  }

  document.addEventListener('click', event => {
    const btn = event.target.closest('[data-max]');

    if (btn) {
      const field = btn.closest('form').elements.amount;
      field.value = btn.dataset.max;
      field.focus();
    }
  });

  document.addEventListener('change', event => {
    if (event.target.id === 'chart-mode') {
      chartMode = event.target.value;
      renderChart();
    }
  });

  document.addEventListener('DOMContentLoaded', init);

  document.addEventListener('htmx:beforeCleanupElement', event => {
    const el = event.detail.elt;

    if (el.id === 'progress-chart' && window.Plotly) {
      Plotly.purge(el);
    }

    if (el._sortable) {
      el._sortable.destroy();
      delete el._sortable;
    }
  });

  document.addEventListener('htmx:afterSettle', init);

  document.addEventListener('htmx:responseError', () =>
    alert('Request failed. Refresh the page before retrying.')
  );

  document.addEventListener('htmx:sendError', () =>
    alert('Local server not reachable. Refresh after reconnecting.')
  );
})();
