"""CSV export of the same read-only ledger used by the History tab."""
import csv
import io
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from .storage import decode_game, hand_ledger


_GENERATED_NAME = re.compile(r"[A-Za-z]{3} \d{1,2}, \d{4}(?: #\d+)?\.csv")


def _safe_name(name):
    # Prevent spreadsheet apps interpreting a player name as a formula.
    if name.lstrip().startswith(('=', '+', '-', '@')) or name.startswith(('\t', '\r', '\n')):
        return "'" + name
    return name


def ledger_csv(ledger):
    """Return UTF-8 CSV bytes (with BOM for Excel compatibility)."""
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    names = [_safe_name(column['name']) for column in ledger['columns']]
    width = len(names) + 1
    rows = (
        ('Initial', 'initial'),
        ('Bets', 'bet'),
        ('Actions', 'status'),
        ('Result', 'result'),
        ('Buy-ins after', 'buyin'),
    )
    for index, hand in enumerate(ledger['hands']):
        if index:
            writer.writerow([''] * width)
        label = f"Hand {hand['number']}"
        if hand.get('final'):
            label += ' — Final game'
        writer.writerow([label, *names])
        if hand.get('unavailable'):
            writer.writerow(['Detailed receipt is unavailable.', *([''] * len(names))])
            continue
        for label, key in rows:
            writer.writerow([label, *(
                '' if cell[key] is None or cell[key] == '—' else cell[key]
                for cell in hand['cells']
            )])
    if not ledger['hands']:
        writer.writerow(['No completed hands yet.', *names])
    return stream.getvalue().encode('utf-8-sig')


def export_directory(root, session_id):
    return Path(root) / f'session-{session_id}'


def _generated_files(directory):
    return (p for p in directory.glob('*.csv') if _GENERATED_NAME.fullmatch(p.name))


def save_history_csv(root, session, display_name):
    """Atomically replace a session export; return its path and content."""
    filename = f'{display_name}.csv'
    if not _GENERATED_NAME.fullmatch(filename):
        raise ValueError('Invalid generated session name.')
    directory = export_directory(root, session.pk)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    content = ledger_csv(hand_ledger(session.history, decode_game(session.state)))
    temp_path = None
    try:
        with NamedTemporaryFile(dir=directory, prefix='.history-', delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(content)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    # Daily labels can change when another session is created/deleted.
    for previous in _generated_files(directory):
        if previous != path:
            previous.unlink(missing_ok=True)
    return path, content


def delete_history_csv(root, session_id):
    """Remove generated files only; leave unrelated files untouched."""
    directory = export_directory(root, session_id)
    for path in _generated_files(directory):
        path.unlink(missing_ok=True)
    if directory.exists() and not any(directory.iterdir()):
        directory.rmdir()
