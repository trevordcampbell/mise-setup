"""Strict comparison of dotted numeric versions."""
import re


def numeric_version(value):
    # Compare only known numeric vendor formats, never a marketing version
    # against an unrelated bundle build or artifact/source hashes.
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', value):
        raise ValueError(f'Unsupported vendor version: {value!r}')
    return tuple(map(int, value.split('.')))


def compare_numeric_versions(installed, available, *, pad=False):
    old, new = numeric_version(installed), numeric_version(available)
    if pad:
        width = max(len(old), len(new))
        old, new = old + (0,) * (width - len(old)), new + (0,) * (width - len(new))
    elif len(old) != len(new):
        raise ValueError(f'Incompatible version formats: {installed!r} and {available!r}')
    return (old > new) - (old < new)
