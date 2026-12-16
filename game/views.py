import logging
from io import BytesIO
from secrets import randbits
from uuid import uuid4
from django.conf import settings
from django.db.models import F
from django.db import OperationalError, transaction
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from .models import Session
from .services import calculations as c
from .services.history_csv import delete_history_csv, export_directory, save_history_csv
from .services.keepalive import keepalive_deadline
from .services.storage import encode, decode_game, decode_receipt, snapshot, chart_data, hand_ledger, editable_buyins, edit_buyin


logger = logging.getLogger(__name__)

def format_session_date(day):
    return f'{day:%b} {day.day}, {day.year}'


def default_name():
    return format_session_date(timezone.localdate())


def named_sessions():
    """Derive consecutive daily labels without altering saved game data."""
    sessions = list(Session.objects.only('pk', 'created_at', 'version').order_by('created_at', 'pk'))
    groups = {}
    for saved in sessions:
        day = timezone.localdate(saved.created_at)
        groups.setdefault(day, []).append(saved)

    for day, group in groups.items():
        label = format_session_date(day)
        for index, saved in enumerate(group, start=1):
            saved.display_name = f'{label} #{index}' if len(group) > 1 else label

    return list(reversed(sessions))


def history_csv_root():
    return settings.HISTORY_CSV_ROOT


def sync_history_csv(session, display_name=None):
    """Best-effort mirror after the database update has succeeded."""
    try:
        root = history_csv_root()
        if (not any(event['kind'] == 'hand' for event in session.history)
                and not export_directory(root, session.pk).exists()):
            return
        if display_name is None:
            display_name = next((saved.display_name for saved in named_sessions()
                                 if saved.pk == session.pk), None)
        if display_name is not None:
            save_history_csv(root, session, display_name)
    except (OSError, ValueError):
        logger.exception('Could not update CSV for session %s', session.pk)


def sync_day_csvs(day):
    """Refresh names of existing exports when same-day sessions are renumbered."""
    for saved in named_sessions():
        if (timezone.localdate(saved.created_at) == day
                and export_directory(history_csv_root(), saved.pk).exists()):
            session = Session.objects.filter(pk=saved.pk).first()
            if session is not None:
                sync_history_csv(session, saved.display_name)


@require_GET
def open_history_csv(request, pk):
    session = get_object_or_404(Session, pk=pk)
    display_name = next((saved.display_name for saved in named_sessions()
                         if saved.pk == pk), None)
    if display_name is None:
        raise Http404
    try:
        path, content = save_history_csv(history_csv_root(), session, display_name)
    except (OSError, ValueError):
        logger.exception('Could not export CSV for session %s', pk)
        return HttpResponse('Could not save the CSV. Check game_history folder permissions and retry.',
                            status=500, content_type='text/plain')
    response = FileResponse(BytesIO(content), as_attachment=True,
                            filename=path.name, content_type='text/csv; charset=utf-8')
    response['Cache-Control'] = 'no-store'
    return response


@require_GET
def index(request):
    session = Session.objects.order_by('-pk').first()
    if session is None:
        session, _ = Session.objects.get_or_create(pk=1, defaults={'name': default_name(), 'state': encode(c.Game())})
    return redirect('home', pk=session.pk)


@require_POST
def new_session(request):
    session = Session.objects.create(name=default_name(), state=encode(c.Game()))
    sync_day_csvs(timezone.localdate(session.created_at))
    response = redirect('settings', pk=session.pk)
    if request.headers.get('HX-Request') == 'true':
        return HttpResponse(headers={'HX-Redirect': response.url})
    return response


def session_finished(game, receipt):
    """Recognize a settled final hand, including existing saved sessions."""
    return bool(game.hand is None and receipt and receipt.before.hand
                and receipt.before.hand.final
                and game.hands_played == receipt.after.hands_played)


def heartbeat_deadline(session, game, finished):
    if not settings.POKER_KEEPALIVE_ENABLED:
        return None
    return keepalive_deadline(session.history, now=timezone.now(),
                              initiated=c.is_initiated(game), finished=finished)


@require_GET
def heartbeat(request, pk):
    # Read-only: no version increment, snapshots, or file writes.
    session = get_object_or_404(Session, pk=pk)
    game = decode_game(session.state)
    receipt = decode_receipt(session.last_receipt) if session.last_receipt else None
    deadline = heartbeat_deadline(session, game, session_finished(game, receipt))
    response = HttpResponse(status=204 if deadline else 410)
    response['Cache-Control'] = 'no-store'
    return response


def context(session, tab, error='', notice=''):
    sessions = named_sessions()
    session_name = next((saved.display_name for saved in sessions if saved.pk == session.pk),
                        format_session_date(timezone.localdate(session.created_at)))
    g = decode_game(session.state)
    h = c.hand_view(g) if g.hand else None
    initiated = c.is_initiated(g)
    rows = list(c.standings(g))
    receipt = decode_receipt(session.last_receipt) if session.last_receipt else None
    finished = session_finished(g, receipt)
    names = {p.id: p.name for p in g.players}
    payments = c.settlement_payments(g) if finished else {}
    incoming = {p.id: [] for p in g.players}
    for payer_id, transfers in payments.items():
        for recipient_id, chips in transfers:
            incoming[recipient_id].append({'name': names[payer_id], 'amount': chips})
    for r in rows:
        r['payments'] = [{'name': names[pid], 'amount': chips}
                         for pid, chips in payments.get(r['id'], ())]
        r['incoming_payments'] = sorted(incoming[r['id']],
                                        key=lambda payment: -payment['amount'])
    if finished:
        converted_net, converted_payments = c.converted_settlement(g, payments)
        converted_incoming = {p.id: [] for p in g.players}
        for payer_id, transfers in converted_payments.items():
            for recipient_id, cents in transfers:
                converted_incoming[recipient_id].append((payer_id, cents))
        for r in rows:
            pid = r['id']
            r['converted_net'] = converted_net[pid]
            r['net_display'] = c.format_settlement_amount(converted_net[pid], signed=True)
            r['converted_payments'] = [
                {'name': names[recipient], 'amount': c.format_settlement_amount(cents)}
                for recipient, cents in converted_payments.get(pid, ())
            ]
            r['converted_incoming'] = [
                {'name': names[payer], 'amount': c.format_settlement_amount(cents)}
                for payer, cents in sorted(converted_incoming[pid], key=lambda item: -item[1])
            ]
    buyin_edits = editable_buyins(session.history, g) if tab == 'home' and not finished else {}
    # Derive UI state from the replayable action log, never from browser state.
    last_actions = {}
    street_actions = {}
    if g.hand and not g.hand.final:
        for index, action in enumerate(g.hand.actions):
            if action.kind == 'next_street':
                street_actions.clear()
            else:
                last_actions[action.player] = (index, action)
                street_actions[action.player] = (index, action)
    for r in rows:
        pid = r['id']
        r['participating'] = bool(h and pid in h.remaining)
        r['live'] = bool(h and pid in h.live)
        r['folded'] = bool(h and pid in h.folded)
        r['can_act'] = bool(h and not g.hand.final and pid in h.live and h.remaining[pid] > 0 and len(h.live) > 1)
        
        r['to_call'] = h.to_call(pid) if r['live'] else 0
        own_max = h.max_raise_to(pid) if r['live'] else 0
        r['max_raise'] = h.effective_max_raise_to(pid) if r['can_act'] else 0
        r['suggested_raise'] = h.min_raise_to if h else 0
        raise_open = r['can_act'] and h.raise_reopened(pid)
        r['can_raise'] = bool(raise_open and r['max_raise'] >= r['suggested_raise'])
        # All-in also allows a short raise up to the effective maximum.
        # If it would merely call, the existing Call button is sufficient.
        r['can_all_in'] = bool(raise_open and r['max_raise'] > h.current_bet)
        r['all_in_capped'] = r['can_all_in'] and own_max > r['max_raise']

        r['street_bet'] = h.street_bets.get(pid, 0) if h else 0
        r['limit'] = c.buy_in_limit(g, pid) if not finished and not h and r['active'] else 0
        r['unlimited'] = r['limit'] is None
        r['can_buy'] = not finished and initiated and r['active'] and not h and (r['unlimited'] or r['limit'] >= g.buy_in_unit)
        r['buyin_edit'] = buyin_edits.get(pid)
        r['action_status'] = ''
        r['edit_action'] = None
        r['show_actions'] = False
        if h and not g.hand.final and r['participating']:
            # Folds and all-ins persist across streets. Matched bets/checks
            # apply only to the current street. A new raise reopens action.
            latest = last_actions.get(pid) if r['folded'] or r['balance'] == 0 else street_actions.get(pid)
            if r['folded']:
                r['action_status'] = 'Folded'
            elif r['balance'] == 0:
                r['action_status'] = 'All-in'
            elif latest and r['to_call'] == 0:
                r['action_status'] = {
                    'check': 'Checked', 'call': 'Called', 'raise_to': 'Raised',
                }.get(latest[1].kind, '')
            if latest:
                index, action = latest
                r['edit_action'] = {'index': index, 'kind': action.kind, 'value': action.value}
                r['action_edit_kind'] = action.kind
                r['action_edit_value'] = action.value
            r['show_actions'] = r['can_act'] and not r['action_status']
    actions = [{'index': i, 'action': a, 'name': names.get(a.player, 'Table')} for i, a in enumerate(g.hand.actions)] if g.hand else []
    pots = [{'kind': p.kind, 'amount': p.amount, 'awards': [(names.get(pid, pid), v) for pid, v in p.awards]} for p in receipt.settlement.pots] if receipt else []
    return {'session': session, 'tab': tab, 'g': g, 'h': h, 'rows': rows, 'actions': actions,
            'street_name': ['Preflop', 'Flop', 'Turn', 'River'][h.street] if h else '',
            'pot': h.pot if h else 0, 'current_bet': h.current_bet if h else 0,
            'total': sum(p.balance for p in g.players), 'pots': pots,
            'can_undo': bool(receipt and g == receipt.after),
            'initiated': initiated, 'finished': finished,
            'can_initiate': not initiated and not h and sum(p.active for p in g.players) >= 2,
            'can_start': not finished and initiated and sum(p.active and p.balance > 0 for p in g.players) >= 2,
            'can_final': not finished and initiated and sum(c.final_remainder(p, g.buy_in_unit) > 0 for p in g.players) >= 2,
            'chart': chart_data(session.history, g) if tab == 'home' else [], 'sessions': sessions,
            'ledger': hand_ledger(session.history, g) if tab == 'history' else None,
            'session_display_name': session_name,
            'error': error, 'notice': notice, 'kinds': ['fold', 'check', 'call', 'raise_to', 'all_in', 'next_street']}


def respond(request, session, tab, error='', notice='', settlement_error='',
            rank_values=None, missing_rank_ids=(), initiation_error='', buyin_error=None,
            invalid_rank_ids=(), action_edit_error=None):
    template = (
        'game/workspace.html'
        if request.headers.get('HX-Request') == 'true'
        else 'game/base.html'
    )

    ctx = context(session, tab, error, notice)
    deadline = heartbeat_deadline(session, ctx['g'], ctx['finished'])
    ctx['keepalive_until'] = int(deadline.timestamp()) if deadline else None
    ctx['show_logout'] = settings.POKER_REQUIRE_LOGIN and request.user.is_authenticated
    ctx['settlement_error'] = settlement_error
    ctx['initiation_error'] = initiation_error
    rank_values = rank_values or {}
    for row in ctx['rows']:
        row['rank_value'] = rank_values.get(row['id'], '')
        row['rank_missing'] = row['id'] in missing_rank_ids
        row['rank_invalid'] = row['id'] in invalid_rank_ids
    if buyin_error:
        player_id, operation, value, message = buyin_error
        row = next((r for r in ctx['rows'] if r['id'] == player_id), None)
        if tab == 'home' and row and (
            (operation == 'edit_buy_in' and row['buyin_edit'])
            or (operation == 'buy_in' and row['can_buy'] and not row['buyin_edit'])
        ):
            row['buyin_error'] = message
            row['buyin_value'] = value
            ctx['error'] = ''
        else:
            ctx['error'] = message
    if action_edit_error:
        index, kind, value, message = action_edit_error
        row = next((r for r in ctx['rows']
                    if r['action_status'] and r['edit_action']
                    and r['edit_action']['index'] == index), None)
        if tab == 'home' and row:
            if kind in ('fold', 'check', 'call', 'raise_to', 'all_in'):
                row['action_edit_kind'] = kind
            row['action_edit_value'] = value
            row['action_edit_error'] = message
            ctx['error'] = ''
        else:
            ctx['error'] = message
    ctx['edit_index'] = None
    if tab == 'history' and request.method == 'GET':
        try:
            index = int(request.GET.get('edit', ''))
            if 0 <= index < len(ctx['actions']):
                ctx['edit_index'] = index
        except (TypeError, ValueError):
            pass

    return render(request, template, ctx)


@require_GET
def page(request, pk, tab):
    return respond(request, get_object_or_404(Session, pk=pk), tab)


def integer(data, key):
    try:
        return int(data.get(key, ''))
    except (TypeError, ValueError):
        raise c.GameError(f'Enter a valid whole number for {key.replace("_", " ")}.') from None


def action_from(data):
    kind = data.get('kind', '')
    return c.Action(kind, None if kind == 'next_street' else data.get('player'),
                    integer(data, 'amount') if kind == 'raise_to' else None)


@require_POST
def change(request, pk, tab):
    if tab not in ('home', 'settings', 'history'):
        raise Http404
    session = get_object_or_404(Session, pk=pk)
    d = request.POST
    g = decode_game(session.state)
    history = list(session.history)
    receipt = session.last_receipt
    seed = session.pending_seed
    op = d.get('op')
    pid = d.get('player', '')
    try:
        if tab == 'history':
            c.require(op in ('edit', 'delete_action', 'undo_action'),
                      'Only current-hand action corrections are allowed in History.')
        if op == 'delete_session':
            c.require(tab == 'settings', 'Delete sessions from Settings.')
            c.require(d.get('confirm_delete') == 'yes', 'Confirm session deletion first.')
            # The form belongs to the selected page, but the target is the row
            # whose trash icon was clicked. Validate that row's own revision.
            target_pk = integer(d, 'delete_session_id') if 'delete_session_id' in d else pk
            target_version = integer(d, 'version')
            with transaction.atomic():
                target = Session.objects.filter(pk=target_pk, version=target_version).first()
                deleted, _ = Session.objects.filter(pk=target_pk, version=target_version).delete()
                c.require(deleted == 1, 'The game changed. Review the refreshed screen and try again.')
                next_session = Session.objects.filter(pk=pk).first()
                if next_session is None:
                    next_session = Session.objects.order_by('-pk').first()
                if next_session is None:
                    next_session = Session.objects.create(name=default_name(), state=encode(c.Game()))
            try:
                delete_history_csv(history_csv_root(), target_pk)
            except OSError:
                logger.exception('Could not remove CSV for session %s', target_pk)
            if target is not None:
                sync_day_csvs(timezone.localdate(target.created_at))
            response = redirect('settings', pk=next_session.pk)
            if request.headers.get('HX-Request') == 'true':
                return HttpResponse(headers={'HX-Redirect': response.url})
            return response
        c.require(integer(d, 'version') == session.version, 'The game changed. Review the refreshed screen and try again.')
        if session_finished(g, decode_receipt(receipt) if receipt else None):
            c.require(op == 'undo_hand',
                      'Game completed. Reopen the final hand to make corrections or create a new session.')
        if op == 'initiate':
            if (tab == 'settings' and not c.is_initiated(g)
                    and g.hand is None and g.hands_played == 0
                    and sum(p.active for p in g.players) < 2):
                return respond(request, session, tab,
                               initiation_error='Add at least two players')
            g = c.initiate_game(g)
            history.append({**snapshot(g, 'initiate', amount=g.buy_in_unit),
                            'initiated_at': timezone.now().isoformat()})
            g = c.start_hand(g)
            seed = str(randbits(64))
        elif op == 'add':
            pid = uuid4().hex
            player_name = d.get('name', '').strip()
            c.require(0 < len(player_name) <= 40, 'Enter a player name (1–40 characters).')
            g = c.add_player(g, pid, player_name)
            history.append(snapshot(g, 'join', pid))
        elif op == 'remove_player':
            c.require(tab == 'settings', 'Remove players from Settings.')
            g = c.remove_draft_player(g, pid)
            c.require(receipt is None and all(e['kind'] in ('join', 'leave', 'rejoin')
                      and e['hand'] == 0 for e in history),
                      'Cannot remove a player from a session with recorded transactions.')
            # Drop this draft player's events and remove their ID from all
            # surviving snapshots, so charts and ledger never include them.
            history = [
                {**e, 'players': {key: value for key, value in e['players'].items()
                                  if key != pid}}
                for e in history if e.get('player') != pid
            ]
        elif op == 'rename':
            player_name = d.get('name', '').strip()
            c.require(0 < len(player_name) <= 40, 'Enter a player name (1–40 characters).')
            g = c.rename_player(g, pid, player_name)
        elif op == 'reorder':
            g = c.reorder_players(g, d.get('order', '').split(','))
        elif op == 'move':
            ids = [p.id for p in g.players]
            c.require(pid in ids, 'Unknown player.')
            i = ids.index(pid)
            j = i + integer(d, 'direction')
            c.require(0 <= j < len(ids), 'Already at the end of the seating order.')
            ids[i], ids[j] = ids[j], ids[i]
            g = c.reorder_players(g, ids)
        elif op in ('buy_in', 'edit_buy_in'):
            try:
                if op == 'buy_in':
                    c.require(c.is_initiated(g), 'Initiate the game before buying in.')
                    chips = integer(d, 'amount')
                    g = c.buy_in(g, pid, chips)
                    history.append(snapshot(g, op, pid, chips))
                else:
                    c.require(tab == 'home', 'Edit buy-ins from Home.')
                    g, history = edit_buyin(history, g, pid, integer(d, 'amount'))
            except c.GameError as e:
                if tab != 'home':
                    raise
                return respond(request, session, tab, buyin_error=(
                    pid, op, d.get('amount', ''), str(e)
                ))
        elif op in ('leave', 'rejoin'):
            g = (c.leave_player if op == 'leave' else c.rejoin_player)(g, pid)
            history.append(snapshot(g, op, pid))
        elif op == 'buy_in_unit':
            c.require(tab == 'settings', 'Change minimum buy-in in Settings.')
            g = c.set_buy_in_unit(g, integer(d, 'amount'))
        elif op == 'conversion_rate':
            c.require(tab == 'settings', 'Change conversion rate in Settings.')
            g = c.set_conversion_rate(g, integer(d, 'amount'))
        elif op == 'ante':
            g = c.set_ante(g, integer(d, 'amount'))
        elif op in ('start', 'start_final'):
            c.require(c.is_initiated(g), 'Initiate the game in Settings first.')
            g = c.start_hand(g, final=op == 'start_final')
            seed = str(randbits(64))
        elif op == 'action':
            g = c.act(g, action_from(d))
        elif op == 'edit':
            index = integer(d, 'index')
            try:
                g = c.edit_action(g, index, action_from(d))
            except c.GameError as e:
                if tab != 'home':
                    raise
                # A rejected correction has no side effects. Reopen its
                # inline editor with the attempted values and replay error.
                return respond(request, session, tab, action_edit_error=(
                    index, d.get('kind', ''), d.get('amount', ''), str(e)
                ))
        elif op == 'delete_action':
            g = c.edit_action(g, integer(d, 'index'), None)
        elif op == 'undo_action':
            c.require(g.hand is not None and bool(g.hand.actions), 'No action to undo.')
            g = c.edit_action(g, len(g.hand.actions)-1, None)
        elif op == 'cancel':
            g = c.cancel_hand(g)
            seed = ''
        elif op == 'settle':
            try:
                c.require(g.hand is not None, 'No open hand.')

                ranks = {
                    p: integer(d, f'rank_{p}')
                    for p in c.hand_view(g).live
                    if d.get(f'rank_{p}', '').strip()
                }

                g, result = c.settle_hand(
                    g,
                    ranks,
                    seed=int(seed) if seed else randbits(64)
                )

            except c.GameError as e:
                if tab != 'home' or g.hand is None:
                    raise

                return respond(
                    request,
                    session,
                    tab,
                    settlement_error=str(e),
                    rank_values={
                        p: d.get(f'rank_{p}', '')
                        for p in c.hand_view(g).live
                    },
                    missing_rank_ids=(
                        e.eligible if isinstance(e, (c.MissingWinnerRank, c.InvalidWinnerRanks)) else ()
                    ),
                    invalid_rank_ids=(
                        e.invalid if isinstance(e, c.InvalidWinnerRanks) else ()
                    )
                )

            receipt = encode(result)
            history.append(snapshot(g, 'hand', receipt=result))
            seed = ''
        elif op == 'undo_hand':
            c.require(receipt is not None, 'No completed hand to undo.')
            result = decode_receipt(receipt)
            g = c.undo_hand(g, result)
            c.require(bool(history) and history[-1]['kind'] == 'hand', 'History does not match the latest hand.')
            history.pop()
            receipt = next((e['receipt'] for e in reversed(history) if e['kind'] == 'hand'), None)
            seed = str(result.seed)
        else:
            raise c.GameError('Unknown operation.')
        c.check_balance(g)
        # One conditional SQL UPDATE commits all JSON and the revision atomically.
        # Stale tabs or repeat submissions cannot spend chips twice.
        updated = Session.objects.filter(pk=pk, version=session.version).update(
            state=encode(g), history=history, last_receipt=receipt, pending_seed=seed,
            version=F('version')+1)
        c.require(updated == 1, 'The game changed. Review the refreshed screen and try again.')
    except (c.GameError, OperationalError) as e:
        session.refresh_from_db()
        return respond(request, session, tab, error=str(e) if isinstance(e, c.GameError) else 'Database busy. Please retry.')
    session.refresh_from_db()
    if op in ('settle', 'undo_hand', 'buy_in', 'edit_buy_in', 'rename', 'add', 'remove_player'):
        sync_history_csv(session)
    if op == 'initiate':
        response = redirect('home', pk=pk)
        if request.headers.get('HX-Request') == 'true':
            return HttpResponse(headers={'HX-Redirect': response.url})
        return response
    if request.headers.get('HX-Request') != 'true':
        return redirect(tab, pk=pk)
    return respond(request, session, tab, notice='Hand settled.' if op == 'settle' else '')
