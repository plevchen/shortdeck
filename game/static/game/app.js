(() => {
  const palette = ['#2563eb','#16a34a','#ea580c','#9333ea','#0891b2','#be123c','#a16207','#475569','#db2777','#0f766e'];
  let openHistoryHand = null;
  const number = new Intl.NumberFormat('en-US');
  let chartObserver = null;
  let observedPlot = null;
  let chartFrame = 0;
  let lastSize = '';
  function displayPlotEnabled() {
    return document.documentElement.dataset.displayPlot !== 'off';
  }

  function syncPlotToggle() {
    document.querySelectorAll('[data-display-plot-toggle]').forEach(toggle => {
      toggle.checked = displayPlotEnabled();
    });
  }

  function observeChart() {
    const plot = displayPlotEnabled() ? document.getElementById('progress-chart') : null;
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
    if (!displayPlotEnabled()) return;
    const plot = document.getElementById('progress-chart');
    const source = document.getElementById('chart-data');

    if (!plot || !source) return;

    if (!window.Plotly) {
      plot.textContent = 'Plotly could not load. Check your local static files.';
      return;
    }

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
        y: points.map(e => e.net),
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
          y: buys.map(e => e.net),
          customdata: buys.map(e => e.amount),
          marker: {
            color: color,
            size: 16,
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
        y: last.net,
        name: p.name,
        color: palette[p.color_index % palette.length],
        label: safe(p.name) + ': ' + number.format(last.net)
      };
    });

    const chartHeight = height;
    const fontFamily = 'system-ui, sans-serif';
    const measure = document.createElement('canvas').getContext('2d');
    const tvSize = window.innerWidth >= 1536;
    const axisFontSize = width >= 600 ? 24 : width >= 440 ? 20 : 15;
    const topMargin = 14;
    const bottomMargin = axisFontSize + 16;
    const plotHeight = Math.max(1, chartHeight - topMargin - bottomMargin);
    const allPoints = players.flatMap(p => p.points);

    function textWidth(text, size) {
      if (!measure) return String(text).length * size * .62;
      measure.font = `${size}px ${fontFamily}`;
      return measure.measureText(String(text)).width;
    }

    // Y-axis numbers are hidden; reserve only a small left margin.
    const leftMargin = 16;
    const labelBudget = Math.max(24, Math.min(Math.floor(width * .48), width - leftMargin - 100));
    // Match the table's player-name size on desktop and TV screens.
    // Shrink only if the actual text or the number of players requires it.
    let endpointFontSize = Math.max(12, Math.min(tvSize ? 36 : 30,
      Math.floor(plotHeight / Math.max(1, endpoints.length + 1)) - 7));
    function widestLabel() {
      return Math.max(0, ...endpoints.map(e => textWidth(e.name + ': ' + number.format(e.y), endpointFontSize)));
    }
    while (endpointFontSize > 12 && widestLabel() + 16 > labelBudget) {
      endpointFontSize--;
    }
    const rightMargin = Math.min(labelBudget, Math.max(16, Math.ceil(widestLabel()) + 16));

    const lastHand = Math.max(0, ...allPoints.map(e => e.x));
    const approximateStep = Math.max(1, Math.ceil(lastHand / 12));
    const tickStep = lastHand > 20
      ? Math.ceil(approximateStep / 5) * 5
      : approximateStep;

    let xRange, yRange;

    if (endpoints.length) {
      const minY = Math.min(...allPoints.map(e => e.net));
      const maxY = Math.max(...allPoints.map(e => e.net));
      const span = Math.max(maxY - minY, 1000);
      const padding = span * 0.10;
      yRange = [minY - padding, maxY + padding];
      const minX = Math.min(0, ...allPoints.map(e => e.x));
      const maxX = lastHand;
      const xPad = Math.max(1, maxX - minX) * 0.04;
      xRange = [minX - xPad, maxX + xPad];

      // Keep large labels apart, even for players with the same result.
      const pixelGap = Math.min(endpointFontSize + 7,
        plotHeight / Math.max(1, endpoints.length + 1));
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
          textfont: {color: e.color, size: endpointFontSize, family: fontFamily},
          line: {color: e.color, width: 1},
          cliponaxis: false,
          hoverinfo: 'skip'
        });
      }
    }

    Plotly.react(plot, traces, {
      template: {},
      autosize: false,
      width,
      height: chartHeight,

      margin: {
        l: leftMargin,
        r: rightMargin,
        t: topMargin,
        b: bottomMargin,
        autoexpand: false
      },

      font: {
        family: fontFamily,
        color: '#475569',
        size: axisFontSize
      },

      paper_bgcolor: '#fff',
      plot_bgcolor: '#fff',

      xaxis: {
        tickmode: 'linear',
        tick0: 0,
        dtick: tickStep,
        tickformat: 'd',
        rangemode: 'tozero',
        ...(xRange ? {range: xRange} : {}),
        showgrid: false,
        minor: {showgrid: false},
        zeroline: false,
        showline: true,
        linecolor: '#cbd5e1',
        tickfont: {size: axisFontSize},
        fixedrange: true
      },

      yaxis: {
        ...(yRange ? {range: yRange} : {}),
        showticklabels: false,
        ticks: '',
        showgrid: false,
        minor: {showgrid: false},
        zeroline: false,
        showline: true,
        linecolor: '#cbd5e1',
        fixedrange: true
      },

      showlegend: false,

      shapes: [{
        type: 'line',
        xref: 'paper',
        yref: 'y',
        x0: 0,
        x1: 1,
        y0: 0,
        y1: 0,
        layer: 'below',
        line: {
          color: '#9ca3af',
          width: 2,
          dash: 'dash'
        }
      }],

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
    syncPlotToggle();
    document.querySelectorAll('[data-home-action-form]').forEach(syncHomeActionAmount);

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

  function setSessionCreateConfirmation(open) {
    const panel = document.getElementById('session-create-confirmation');
    const toggle = document.getElementById('session-create-toggle');
    if (!panel || !toggle) return;

    panel.hidden = !open;
    toggle.hidden = open;
    toggle.classList.toggle('inline-flex', !open);
    toggle.setAttribute('aria-expanded', String(open));

    if (open) {
      document.getElementById('session-create-submit')?.focus({preventScroll: true});
    } else {
      toggle.focus({preventScroll: true});
    }
  }

  // Use the browser's constraint checks without its native validation popup.
  // Delegated listeners also work on forms replaced by HTMX.
  function buyinMessage(field) {
    const validity = field.validity;
    if (validity.badInput || validity.valueMissing) return 'Enter a valid buy-in amount.';
    if (validity.rangeUnderflow) return `Minimum buy-in is ${number.format(Number(field.min))} chips.`;
    if (validity.rangeOverflow) return `Maximum buy-in is ${number.format(Number(field.max))} chips.`;
    if (validity.stepMismatch) return `Buy-in must be a multiple of ${number.format(Number(field.step))} chips.`;
    return validity.valid ? '' : 'Enter a valid buy-in amount.';
  }

  function showBuyinError(form, message) {
    const field = form.elements.amount;
    const group = form.closest('[data-buyin-group]') || form;
    const error = group.querySelector('[data-buyin-error]');
    field.setAttribute('aria-invalid', String(Boolean(message)));
    error.textContent = message;
    error.hidden = !message;
  }

  document.addEventListener('submit', event => {
    const form = event.target;
    if (!form.matches('[data-buyin-form]')) return;
    const field = form.elements.amount;
    const message = buyinMessage(field);
    showBuyinError(form, message);
    if (message) {
      event.preventDefault();
      event.stopImmediatePropagation();
      field.focus({preventScroll: true});
    }
  }, true);

  document.addEventListener('input', event => {
    const field = event.target;
    const form = field.closest('[data-buyin-form]');
    if (form && field === form.elements.amount && field.getAttribute('aria-invalid') === 'true') {
      showBuyinError(form, buyinMessage(field));
    }
  });

  document.addEventListener('click', event => {
    const cancel = event.target.closest('[data-buyin-cancel]');
    if (!cancel) return;
    const form = cancel.closest('[data-buyin-form]');
    const field = form.elements.amount;
    field.value = field.dataset.originalAmount;
    showBuyinError(form, '');
    const editor = form.closest('details');
    editor.open = false;
    editor.querySelector('summary')?.focus({preventScroll: true});
  });

  // Pressing Enter in the name field must also show the confirmation first.
  // Capture before HTMX handles the form submission.
  document.addEventListener('submit', event => {
    if (event.target.id !== 'session-create-form') return;
    const panel = document.getElementById('session-create-confirmation');
    if (panel && panel.hidden) {
      event.preventDefault();
      event.stopImmediatePropagation();
      setSessionCreateConfirmation(true);
    }
  }, true);

  document.addEventListener('click', event => {
    const createToggle = event.target.closest('[data-session-create-toggle]');
    const createCancel = event.target.closest('[data-session-create-cancel]');
    if (createToggle || createCancel) {
      const panel = document.getElementById('session-create-confirmation');
      if (panel) setSessionCreateConfirmation(createCancel ? false : panel.hidden);
      return;
    }

    const handCancelToggle = event.target.closest('[data-hand-cancel-toggle]');
    const handCancelDismiss = event.target.closest('[data-hand-cancel-dismiss]');
    if (handCancelToggle || handCancelDismiss) {
      const panel = document.getElementById('hand-cancel-confirmation');
      const toggle = document.getElementById('hand-cancel-toggle');
      if (!panel || !toggle) return;

      const open = !handCancelDismiss && panel.hidden;
      panel.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));

      if (open) {
        panel.querySelector('[data-hand-cancel-dismiss]')?.focus({preventScroll: true});
      } else {
        toggle.focus({preventScroll: true});
      }
      return;
    }

    const handReopenToggle = event.target.closest('[data-hand-reopen-toggle]');
    const handReopenDismiss = event.target.closest('[data-hand-reopen-dismiss]');
    if (handReopenToggle || handReopenDismiss) {
      const panel = document.getElementById('hand-reopen-confirmation');
      const toggle = document.getElementById('hand-reopen-toggle');
      if (!panel || !toggle) return;

      const open = !handReopenDismiss && panel.hidden;
      panel.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));

      if (open) {
        panel.querySelector('[data-hand-reopen-dismiss]')?.focus({preventScroll: true});
      } else {
        toggle.focus({preventScroll: true});
      }
      return;
    }

    const leaveToggle = event.target.closest('[data-player-leave-toggle]');
    const leaveCancel = event.target.closest('[data-player-leave-cancel]');
    if (leaveToggle || leaveCancel) {
      const row = (leaveToggle || leaveCancel).closest('[data-player-id]');
      const panel = row?.querySelector('[data-player-leave-panel]');
      const toggle = row?.querySelector('[data-player-leave-toggle]');
      if (!panel || !toggle) return;

      const open = !leaveCancel && panel.hidden;
      document.querySelectorAll('[data-player-leave-panel]').forEach(other => {
        other.hidden = true;
        other.closest('[data-player-id]')
          ?.querySelector('[data-player-leave-toggle]')
          ?.setAttribute('aria-expanded', 'false');
      });

      panel.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));
      if (open) {
        panel.querySelector('[data-player-leave-cancel]')?.focus({preventScroll: true});
      } else {
        toggle.focus({preventScroll: true});
      }
      return;
    }

    const deleteToggle = event.target.closest('[data-session-delete-toggle]');
    const deleteCancel = event.target.closest('[data-session-delete-cancel]');
    if (deleteToggle || deleteCancel) {
      const row = (deleteToggle || deleteCancel).closest('[data-session-delete-row]');
      const panel = row?.querySelector('[data-session-delete-panel]');
      const toggle = row?.querySelector('[data-session-delete-toggle]');
      if (!panel || !toggle) return;

      const open = !deleteCancel && panel.hidden;
      // Only one confirmation should be visible at a time.
      document.querySelectorAll('[data-session-delete-row]').forEach(other => {
        other.querySelector('[data-session-delete-panel]').hidden = true;
        other.querySelector('[data-session-delete-toggle]').setAttribute('aria-expanded', 'false');
      });
      panel.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));
      if (open) {
        panel.querySelector('[data-session-delete-cancel]')?.focus({preventScroll: true});
      } else {
        toggle.focus({preventScroll: true});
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
    if (event.target.matches('[data-display-plot-toggle]')) {
      const value = event.target.checked ? 'on' : 'off';
      document.documentElement.dataset.displayPlot = value;
      try {
        localStorage.setItem('poker-display-plot', value);
      } catch (_) {
        // The current page still works if browser storage is unavailable.
      }
      syncPlotToggle();
      observeChart();
      renderChart();
    }
  });

  // Inline Home action corrections. The amount is relevant only to Raise.
  function syncHomeActionAmount(form) {
    const raise = form.elements.kind.value === 'raise_to';
    const amount = form.elements.amount;
    form.querySelector('[data-home-action-amount]').hidden = !raise;
    amount.disabled = !raise;
    amount.required = raise;
  }

  function cancelHomeActionEdit(editor) {
    const form = editor.querySelector('[data-home-action-form]');
    form.elements.kind.value = form.dataset.originalKind;
    form.elements.amount.value = form.dataset.originalAmount;
    form.querySelector('[data-home-action-error]').hidden = true;
    syncHomeActionAmount(form);
    editor.open = false;
    editor.querySelector('summary').focus({preventScroll: true});
  }

  document.addEventListener('change', event => {
    const form = event.target.closest('[data-home-action-form]');
    if (form && event.target.name === 'kind') syncHomeActionAmount(form);
  });

  document.addEventListener('click', event => {
    const cancel = event.target.closest('[data-home-action-cancel]');
    if (!cancel) return;
    const editor = cancel.closest('[data-home-action-editor]');
    if (editor) cancelHomeActionEdit(editor);
  });

  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    const editor = event.target.closest('[data-home-action-editor]');
    if (!editor || !editor.open) return;
    event.preventDefault();
    cancelHomeActionEdit(editor);
  });

  // Inline player renaming; delegated events survive HTMX workspace swaps.
  document.addEventListener('click', event => {
    const toggle = event.target.closest('[data-player-rename-toggle]');
    if (!toggle) return;
    const row = toggle.closest('[data-player-id]');
    const display = row?.querySelector('[data-player-rename-display]');
    const editor = row?.querySelector('[data-player-rename-editor]');
    if (!display || !editor) return;

    display.hidden = true;
    editor.hidden = false;
    const field = editor.querySelector('input[name="name"]');
    field?.focus({preventScroll: true});
    field?.select();
  });

  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    const editor = event.target.closest('[data-player-rename-editor]');
    if (!editor || editor.hidden) return;
    const row = editor.closest('[data-player-id]');
    const display = row?.querySelector('[data-player-rename-display]');
    if (!display) return;
    event.preventDefault();
    editor.querySelector('form').reset();
    editor.hidden = true;
    display.hidden = false;
    display.querySelector('[data-player-rename-toggle]')?.focus({preventScroll: true});
  });

  // Inline game-setting editing; delegated events survive HTMX workspace swaps.
  document.addEventListener('click', event => {
    const toggle = event.target.closest('[data-setting-toggle]');
    if (!toggle || toggle.disabled) return;
    const row = toggle.closest('[data-setting-edit]');
    const display = row?.querySelector('[data-setting-display]');
    const editor = row?.querySelector('[data-setting-editor]');
    if (!display || !editor) return;

    toggle.setAttribute('aria-expanded', 'true');
    display.hidden = true;
    editor.hidden = false;
    const field = editor.querySelector('input[name="amount"]');
    field?.focus({preventScroll: true});
    field?.select();
  });

  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    const editor = event.target.closest('[data-setting-editor]');
    if (!editor || editor.hidden) return;
    const row = editor.closest('[data-setting-edit]');
    const display = row?.querySelector('[data-setting-display]');
    if (!display) return;

    event.preventDefault();
    editor.querySelector('form').reset();
    editor.hidden = true;
    display.hidden = false;
    const toggle = display.querySelector('[data-setting-toggle]');
    toggle?.setAttribute('aria-expanded', 'false');
    toggle?.focus({preventScroll: true});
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
