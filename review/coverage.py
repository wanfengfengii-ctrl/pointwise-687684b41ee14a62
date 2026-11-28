from application.receipts import public_receipt


def calculate_coverage(targets, ordered_strokes, *, session, brush, pending_operations=(), switchable=False):
    target_set = set(targets)
    held = set(pending_operations)
    eligible = [stroke for stroke in ordered_strokes
                if stroke['session'] == session and stroke['brush'] == brush
                and type(stroke['cell']) is int and stroke['cell'] in target_set
                and stroke['operation'] not in held]
    seen = {stroke['cell'] for stroke in eligible}
    covered = [cell for cell in targets if cell in seen]
    missing = [cell for cell in targets if cell not in seen]
    strokes = [public_receipt(stroke, switchable) for stroke in eligible]
    return {'coverage': len(covered), 'covered': covered, 'missing': missing, 'strokes': strokes}
