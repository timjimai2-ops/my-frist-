from ..stock_universe_service import code_of


def deduplicate(rows, eligible, suspended):
    unique, conflicts = {}, set()
    duplicates = outside = 0
    for row in rows:
        code = code_of(row)
        if code in suspended:
            continue
        if code not in eligible:
            outside += 1
        elif code in unique:
            duplicates += 1
            if unique[code] != row:
                conflicts.add(code)
        else:
            unique[code] = row
    return unique, conflicts, duplicates, outside
