"""Export only measured day cells for the native Hermes scan, through a private pipe."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

# Installed together, never resolved through user site packages or the checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hermes_accounting as accounting


def read_days(path, series, now):
    history = accounting.history_module()
    state, _ = accounting.read_history_state(history, path)
    if not state or state.get('cloudSeries') != series or state['profile'] != 'default':
        raise ValueError('unbound journal')
    history.source_id(series)
    if history.instant(state['observedAt']) > now:
        raise ValueError('future observation')
    zone = history.calendar_zone(state['timezone'])
    # The native calendar is local. Do not shift buckets when traveling or
    # after a timezone change. Compare across the entire seven-day window.
    for hours in range(0, 8 * 24 + 1, 6):
        t = now - timedelta(hours=hours)
        if t.astimezone(zone).utcoffset() != t.astimezone().utcoffset():
            raise ValueError('calendar mismatch')
    start = (now.astimezone(zone).date() - timedelta(days=6)).isoformat()
    result = {}
    for bucket in state['buckets']['day']:
        day = bucket['key']
        if day < start:
            continue
        for identity, cell in bucket['sources'].items():
            source = state['sources'][identity]
            if not source['present']:
                continue
            if state['schemaVersion'] == 2:
                cell = history.unpack_cell(cell)
            if not cell['counts']['total_tokens']:
                continue
            # A reset/reappearance day may combine two incarnations. Never
            # charge an older cell against a new balance, even if it grew back.
            if source['baselineAt'] != source['firstObservedAt']:
                baseline = history.instant(source['baselineAt']).astimezone(zone).date()
                if day <= baseline.isoformat():
                    continue
            if identity not in result:
                result[identity] = {'profile': source['profile'],
                                    'counts': [source['counts'][f] for f in accounting.COUNTERS[:4]],
                                    'days': {}}
            result[identity]['days'][day] = [cell['counts'][f] for f in accounting.COUNTERS[:4]]
    return result


if __name__ == '__main__':
    try:
        print(json.dumps(read_days(Path(sys.argv[1]), sys.argv[2], datetime.now(timezone.utc)),
                         separators=(',', ':'), allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        # The native collector still owns the full recorded counter.
        sys.exit(1)
