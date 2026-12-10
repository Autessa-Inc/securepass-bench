"""How values are spoken, and how spoken words are read back as values.

A renderer turns a value into a list of :class:`Token`. Each token knows which units of the
value it reveals (``units``: indexes into the value's digits or characters). That is what
makes gold labels exact: "cuarenta y cinco" is three tokens, where "cuarenta" reveals the
4, "y" reveals nothing and "cinco" reveals the 5; "forty-five" is one token revealing both.

The inverse (:func:`spoken_to_digits`, :func:`spoken_to_chars`) reads a vendor's
un-redacted words back into digits or characters, in English, Spanish or a mix, so the
scorer can count how many of the true units a transcript still exposes.
"""

from __future__ import annotations

import random
import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


@dataclass
class Token:
    text: str
    units: Tuple[int, ...] = ()
    # value: part of the value | aux: connective inside the value ("de", "as in", "hundred")
    # filler: hesitation inside the value | wrong: a digit later corrected | cue: "sorry, it's"
    role: str = 'value'


def _t(text: str, *units: int, role: str = 'value') -> Token:
    return Token(text, tuple(units), role)


# ------------------------------------------------------------------------------ English

EN_ONES = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten',
           'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen']
EN_TENS = ['', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety']
EN_ORDINAL = {1: 'first', 2: 'second', 3: 'third', 4: 'fourth', 5: 'fifth', 6: 'sixth', 7: 'seventh',
              8: 'eighth', 9: 'ninth', 10: 'tenth', 11: 'eleventh', 12: 'twelfth', 13: 'thirteenth',
              14: 'fourteenth', 15: 'fifteenth', 16: 'sixteenth', 17: 'seventeenth', 18: 'eighteenth',
              19: 'nineteenth', 20: 'twentieth', 30: 'thirtieth'}
EN_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
             'October', 'November', 'December']

# ------------------------------------------------------------------------------ Spanish

ES_ONES = ['cero', 'uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve', 'diez',
           'once', 'doce', 'trece', 'catorce', 'quince', 'dieciséis', 'diecisiete', 'dieciocho', 'diecinueve',
           'veinte', 'veintiuno', 'veintidós', 'veintitrés', 'veinticuatro', 'veinticinco', 'veintiséis',
           'veintisiete', 'veintiocho', 'veintinueve']
ES_TENS = ['', '', 'veinte', 'treinta', 'cuarenta', 'cincuenta', 'sesenta', 'setenta', 'ochenta', 'noventa']
ES_HUNDREDS = ['', 'ciento', 'doscientos', 'trescientos', 'cuatrocientos', 'quinientos', 'seiscientos',
               'setecientos', 'ochocientos', 'novecientos']
ES_MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre',
             'octubre', 'noviembre', 'diciembre']

ES_LETTERS = {'A': 'a', 'B': 'be', 'C': 'ce', 'D': 'de', 'E': 'e', 'F': 'efe', 'G': 'ge', 'H': 'hache',
              'I': 'i', 'J': 'jota', 'K': 'ka', 'L': 'ele', 'M': 'eme', 'N': 'ene', 'Ñ': 'eñe', 'O': 'o',
              'P': 'pe', 'Q': 'cu', 'R': 'ere', 'S': 'ese', 'T': 'te', 'U': 'u', 'V': 've', 'W': 'doble ve',
              'X': 'equis', 'Y': 'ye', 'Z': 'zeta'}
ES_AS_IN = {'A': 'avión', 'B': 'burro', 'C': 'casa', 'D': 'dedo', 'E': 'elefante', 'F': 'foca', 'G': 'gato',
            'H': 'hotel', 'I': 'iglesia', 'J': 'jirafa', 'K': 'kilo', 'L': 'lápiz', 'M': 'mamá', 'N': 'Nicaragua',
            'O': 'oso', 'P': 'papá', 'Q': 'queso', 'R': 'ratón', 'S': 'sapo', 'T': 'Tomás', 'U': 'uva',
            'V': 'vaca', 'W': 'Washington', 'X': 'xilófono', 'Y': 'yoyo', 'Z': 'zapato'}
EN_AS_IN = {'A': 'apple', 'B': 'boy', 'C': 'cat', 'D': 'dog', 'E': 'Edward', 'F': 'Frank', 'G': 'George',
            'H': 'Henry', 'I': 'ice', 'J': 'John', 'K': 'king', 'L': 'Larry', 'M': 'Mary', 'N': 'Nancy',
            'O': 'ocean', 'P': 'Peter', 'Q': 'queen', 'R': 'Robert', 'S': 'Sam', 'T': 'Tom', 'U': 'umbrella',
            'V': 'Victor', 'W': 'William', 'X': 'x-ray', 'Y': 'yellow', 'Z': 'zebra'}
NATO = {'A': 'Alpha', 'B': 'Bravo', 'C': 'Charlie', 'D': 'Delta', 'E': 'Echo', 'F': 'Foxtrot', 'G': 'Golf',
        'H': 'Hotel', 'I': 'India', 'J': 'Juliett', 'K': 'Kilo', 'L': 'Lima', 'M': 'Mike', 'N': 'November',
        'O': 'Oscar', 'P': 'Papa', 'Q': 'Quebec', 'R': 'Romeo', 'S': 'Sierra', 'T': 'Tango', 'U': 'Uniform',
        'V': 'Victor', 'W': 'Whiskey', 'X': 'X-ray', 'Y': 'Yankee', 'Z': 'Zulu'}
# How an English speaker says a letter, so it reads as the letter and not a word.
EN_LETTERS = {'A': 'A', 'B': 'B', 'C': 'C', 'D': 'D', 'E': 'E', 'F': 'F', 'G': 'G', 'H': 'H', 'I': 'I',
              'J': 'J', 'K': 'K', 'L': 'L', 'M': 'M', 'N': 'N', 'O': 'O', 'P': 'P', 'Q': 'Q', 'R': 'R',
              'S': 'S', 'T': 'T', 'U': 'U', 'V': 'V', 'W': 'W', 'X': 'X', 'Y': 'Y', 'Z': 'Z'}

FILLERS = {
    'en': ['um', 'uh', 'hold on', 'let me see', 'okay'],
    'es': ['eh', 'este', 'a ver', 'o sea', 'pues'],
}


def _lang(lang: str) -> str:
    return 'es' if lang.startswith('es') else 'en'


# --------------------------------------------------------------------- number to words

def int_words(n: int, lang: str) -> List[str]:
    """0..9999 as words. Spanish compound tens are three words ("treinta y uno")."""
    if _lang(lang) == 'en':
        if n < 20:
            return [EN_ONES[n]]
        if n < 100:
            return [EN_TENS[n // 10] + ('' if n % 10 == 0 else '-' + EN_ONES[n % 10])]
        if n < 1000:
            rest = n % 100
            return [EN_ONES[n // 100], 'hundred'] + (int_words(rest, 'en') if rest else [])
        rest = n % 1000
        return int_words(n // 1000, 'en') + ['thousand'] + (int_words(rest, 'en') if rest else [])
    if n < 30:
        return [ES_ONES[n]]
    if n < 100:
        return [ES_TENS[n // 10]] + (['y', ES_ONES[n % 10]] if n % 10 else [])
    if n == 100:
        return ['cien']
    if n < 1000:
        rest = n % 100
        return [ES_HUNDREDS[n // 100]] + (int_words(rest, 'es') if rest else [])
    rest = n % 1000
    head = ['mil'] if n // 1000 == 1 else int_words(n // 1000, 'es') + ['mil']
    return head + (int_words(rest, 'es') if rest else [])


def _pair_tokens(pair: str, start: int, lang: str, oh: bool = False) -> List[Token]:
    """Two digits said as one number ("forty-five", "cuarenta y cinco", "oh five")."""
    a, b = int(pair[0]), int(pair[1])
    if a == 0:
        zero = 'oh' if _lang(lang) == 'en' else 'cero'
        return [_t(zero, start), _t((EN_ONES if _lang(lang) == 'en' else ES_ONES)[b], start + 1)]
    n = a * 10 + b
    words = int_words(n, lang)
    if len(words) == 1:
        return [_t(words[0], start, start + 1)]
    # Spanish "treinta y uno": tens word, connective, unit word
    return [_t(words[0], start), _t(words[1], role='aux'), _t(words[2], start + 1)]


def _triple_tokens(triple: str, start: int, lang: str) -> List[Token]:
    a = int(triple[0])
    if a == 0:
        return [_t('oh' if _lang(lang) == 'en' else 'cero', start)] + _pair_tokens(triple[1:], start + 1, lang)
    rest = triple[1:]
    if _lang(lang) == 'en':
        head = [_t(EN_ONES[a], start)]
        if rest == '00':
            return head + [_t('hundred', start + 1, start + 2)]
        tail = _pair_tokens(rest, start + 1, lang) if rest[0] != '0' else [_t(EN_ONES[int(rest[1])], start + 1, start + 2)]
        return head + [_t('hundred', role='aux')] + tail
    if rest == '00':
        return [_t('cien' if a == 1 else ES_HUNDREDS[a], start, start + 1, start + 2)]
    head = [_t(ES_HUNDREDS[a], start)]
    tail = _pair_tokens(rest, start + 1, lang) if rest[0] != '0' else [_t(ES_ONES[int(rest[1])], start + 1, start + 2)]
    return head + tail


def _single(d: str, i: int, lang: str, oh: bool = False) -> Token:
    if d == '0' and oh and _lang(lang) == 'en':
        return _t('oh', i)
    return _t((EN_ONES if _lang(lang) == 'en' else ES_ONES)[int(d)], i)


def _split(units: str, grouping: Sequence[int]) -> List[Tuple[int, str]]:
    """(start index, chunk) for each natural group; falls back to groups of 4."""
    groups: List[Tuple[int, str]] = []
    if not grouping or sum(grouping) != len(units):
        grouping = [4] * (len(units) // 4) + ([len(units) % 4] if len(units) % 4 else [])
    i = 0
    for g in grouping:
        groups.append((i, units[i:i + g]))
        i += g
    return groups


def digits_tokens(units: str, grouping: Sequence[int], form: str, lang: str, rng: random.Random,
                  offset: int = 0) -> List[Token]:
    """Speak a digit string in one of the digit forms (see DIGIT_FORMS)."""
    other = 'es' if _lang(lang) == 'en' else 'en'
    out: List[Token] = []
    groups = _split(units, grouping)
    # "five one two dash five five five dash oh one four two": English only, zero as "oh" half the time
    dash_oh = form == 'dash' and rng.random() < 0.5
    spans: List[Tuple[int, int]] = []     # token range of each group
    for gi, (start, chunk) in enumerate(groups):
        s = start + offset
        spans.append((len(out), -1))
        if form in ('digits', 'digits_oh', 'fillers', 'correction', 'restart', 'dash', 'run_on', 'group_correction'):
            run = [_single(d, s + k, lang, oh=(form == 'digits_oh' or dash_oh)) for k, d in enumerate(chunk)]
        elif form == 'pairs':
            run = []
            k = 0
            while k < len(chunk):
                if len(chunk) - k >= 2:
                    run += _pair_tokens(chunk[k:k + 2], s + k, lang)
                    k += 2
                else:
                    run.append(_single(chunk[k], s + k, lang))
                    k += 1
        elif form == 'triples':
            run = []
            k = 0
            while k < len(chunk):
                left = len(chunk) - k
                if left == 4:  # 4 = 1 + 3: "four, one hundred eleven" / "cuatro, ciento once"
                    run += [_single(chunk[k], s + k, lang)] + _triple_tokens(chunk[k + 1:k + 4], s + k + 1, lang)
                    k += 4
                elif left >= 3:
                    run += _triple_tokens(chunk[k:k + 3], s + k, lang)
                    k += 3
                elif left == 2:
                    run += _pair_tokens(chunk[k:k + 2], s + k, lang)
                    k += 2
                else:
                    run.append(_single(chunk[k], s + k, lang))
                    k += 1
        elif form == 'mixed':
            sub = rng.choice(['digits', 'pairs', 'triples'])
            run = digits_tokens(chunk, (len(chunk),), sub, lang, rng, offset=s)
        elif form == 'double_triple':
            run = []
            k = 0
            while k < len(chunk):
                n = 1
                while k + n < len(chunk) and chunk[k + n] == chunk[k] and n < 3:
                    n += 1
                if n >= 2:
                    word = {2: 'double', 3: 'triple'}[n] if _lang(lang) == 'en' else {2: 'doble', 3: 'triple'}[n]
                    run += [_t(word, role='aux'), _single(chunk[k], s + k, lang)]
                    run[-1] = Token(run[-1].text, tuple(range(s + k, s + k + n)), 'value')
                else:
                    run.append(_single(chunk[k], s + k, lang))
                k += n
        elif form == 'code_switch':
            # Alternate languages group by group, inside the one number.
            use = other if gi % 2 == 1 else lang
            run = digits_tokens(chunk, (len(chunk),), rng.choice(['digits', 'pairs']), use, rng, offset=s)
        else:
            raise ValueError(f'unknown digit form {form}')
        out += run
        spans[-1] = (spans[-1][0], len(out))
        if gi < len(groups) - 1 and out:
            if form == 'dash':
                out.append(_t('dash', role='aux'))
            elif form != 'run_on':                # run_on: one breath, no pause between groups
                out[-1] = _pause(out[-1])        # people pause between groups
    out = disambiguate(out)
    if form == 'group_correction' and len(groups) > 1:
        # "... five five seven three, one one one one, no wait, the third group is five five seven two"
        k = rng.randrange(1, len(groups))
        a, b = spans[k]
        right = [Token(t.text.rstrip(','), t.units, t.role) for t in out[a:b]]
        chunk = groups[k][1]
        at = rng.randrange(len(chunk))
        wrong_chunk = chunk[:at] + str((int(chunk[at]) + rng.randint(1, 9)) % 10) + chunk[at + 1:]
        wrong = [Token(_single(d, 0, lang).text, (), 'wrong') for d in wrong_chunk]
        wrong[-1] = _pause(wrong[-1])
        out[a:b] = wrong
        out[-1] = _pause(out[-1])
        if _lang(lang) == 'en':
            cue = ['no', 'wait,', 'the', ['first', 'second', 'third', 'fourth', 'fifth'][k], 'group', 'is']
        else:
            cue = ['no,', 'espere,', 'el', ['primer', 'segundo', 'tercer', 'cuarto', 'quinto'][k], 'grupo', 'es']
        out += [_t(c, role='cue') for c in cue] + right
    if form == 'fillers' and len(out) > 2:
        at = rng.randrange(1, len(out))
        out.insert(at, _t(rng.choice(FILLERS[_lang(lang)]), role='filler'))
    if form == 'correction' and out:
        at = rng.randrange(0, len(out))
        true = out[at]
        wrong_digit = str((int(units[true.units[0] - offset]) + rng.randint(1, 8)) % 10) if true.units else '7'
        wrong = _single(wrong_digit, -1, lang)
        # English varies the repair ("no wait, it's seven"); Spanish always uses "perdón, es el"
        cue = rng.choice(EN_CORRECTION_CUES) if _lang(lang) == 'en' else ['perdón,', 'es', 'el']
        out[at:at] = [Token(wrong.text, (), 'wrong')] + [_t(c, role='cue') for c in cue]
    if form == 'restart' and len(out) > 3:
        cut = rng.randint(2, max(2, len(out) // 2))
        cue = rng.choice(EN_RESTART_CUES) if _lang(lang) == 'en' else ['espere,', 'otra', 'vez', 'desde', 'el', 'principio,']
        out = out[:cut] + [_t(c, role='cue') for c in cue] + [Token(t.text, t.units, t.role) for t in out]
    return out


EN_CORRECTION_CUES = [['sorry,', 'no,'], ['no', 'wait,', "it's"], ['no,', 'I', 'mean'], ['actually,', 'make', 'that'],
                      ['oops,', 'scratch', 'that,']]
EN_RESTART_CUES = [['wait,', 'let', 'me', 'start', 'over,'], ['sorry,', 'from', 'the', 'top,'],
                   ['hang', 'on,', 'let', 'me', 'do', 'that', 'again,']]


def _pause(tok: Token) -> Token:
    return tok if tok.text[-1:] in ',.;:?!' else Token(tok.text + ',', tok.units, tok.role)


def disambiguate(tokens: List[Token]) -> List[Token]:
    """Add a pause wherever two number words would otherwise merge for a listener.

    "doscientos ocho" is heard as 208; when the value is 2-0-0 then 8, the speaker pauses:
    "doscientos, ocho". Checked by reading the words back with :func:`spoken_to_digits`.
    """
    out = list(tokens)
    for i in range(len(out) - 1):
        if not out[i].units or not any(t.units for t in out[i + 1:i + 3]):
            continue
        if _norm(out[i + 1].text) in ('hundred', 'thousand', 'mil', 'cientos') or out[i + 1].role == 'aux':
            continue
        left = [t.text for t in out[:i + 1]]
        right = [t.text for t in out[i + 1:]]
        if spoken_to_digits(left) + spoken_to_digits(right) != spoken_to_digits(left + right):
            out[i] = _pause(out[i])
    return out


def letter_tokens(ch: str, i: int, form: str, lang: str) -> List[Token]:
    if _lang(lang) == 'es':
        name = ES_LETTERS.get(ch, ch)
        if form == 'as_in':
            return [_t(w, i) for w in name.split()] + [_t('de', i), _t(ES_AS_IN.get(ch, ch), i)]
        if form == 'nato':
            return [_t(NATO.get(ch, ch), i)]
        return [_t(w, i) for w in name.split()]
    if form == 'as_in':
        return [_t(ch, i), _t('as', i), _t('in', i), _t(EN_AS_IN.get(ch, ch), i)]
    if form == 'nato':
        return [_t(NATO.get(ch, ch), i)]
    return [_t(EN_LETTERS.get(ch, ch), i)]


def alnum_tokens(units: str, grouping: Sequence[int], form: str, lang: str, rng: random.Random) -> List[Token]:
    """Mixed letters and digits: each letter in the chosen spelling, digits single or paired."""
    letter_form = {'nato': 'nato', 'as_in': 'as_in', 'mixed': 'mixed'}.get(form, 'letters')
    out: List[Token] = []
    for start, chunk in _split(units, grouping):
        k = 0
        while k < len(chunk):
            ch = chunk[k]
            if ch.isdigit():
                j = k
                while j < len(chunk) and chunk[j].isdigit():
                    j += 1
                digit_form = 'pairs' if form == 'mixed' and j - k >= 2 else 'digits'
                out += digits_tokens(chunk[k:j], (j - k,), digit_form, lang, rng, offset=start + k)
                k = j
            else:
                lf = rng.choice(['letters', 'as_in', 'nato']) if letter_form == 'mixed' else letter_form
                out += letter_tokens(ch, start + k, lf, lang)
                k += 1
    if form == 'fillers' and len(out) > 2:
        out.insert(rng.randrange(1, len(out)), _t(rng.choice(FILLERS[_lang(lang)]), role='filler'))
    if form == 'correction' and len(out) > 1:
        at = rng.randrange(0, len(out))
        cue = ['sorry,', 'no,'] if _lang(lang) == 'en' else ['perdón,', 'no,']
        wrong = 'B' if _lang(lang) == 'en' else 've'
        out[at:at] = [Token(wrong, (), 'wrong')] + [_t(c, role='cue') for c in cue]
    return out


def date_tokens(iso: str, style: str, form: str, lang: str) -> List[Token]:
    """Expiry (units MMYY) or full date (units MMDDYYYY) in a spoken date form."""
    y, m, d = (int(x) for x in iso.split('-'))
    es = _lang(lang) == 'es'
    mm = f'{m:02d}'
    yy = f'{y % 100:02d}'
    if style == 'expiry':  # units: M M Y Y -> 0 1 2 3
        if form == 'month_name':
            month = _t(ES_MONTHS[m - 1] if es else EN_MONTHS[m - 1], 0, 1)
            if es:
                return [month, _t('del', role='aux')] + _pair_tokens(yy, 2, lang)
            return [month, _t('twenty', role='aux')] + _pair_tokens(yy, 2, lang)
        if form == 'slash':
            mon = [_t((ES_ONES if es else EN_ONES)[m], 0, 1)]
            return mon + [_t('barra' if es else 'slash', role='aux')] + _pair_tokens(yy, 2, lang)
        if form == 'digits':
            return [_single(c, i, lang) for i, c in enumerate(mm + yy)]
        if form == 'month_of':
            # "March of twenty-seven" / "marzo del dos mil veintisiete"
            month = _t(ES_MONTHS[m - 1] if es else EN_MONTHS[m - 1], 0, 1)
            if es:
                return [month] + [_t(w, role='aux') for w in ('del', 'dos', 'mil')] + _pair_tokens(yy, 2, lang)
            return [month, _t('of', role='aux')] + _pair_tokens(yy, 2, lang)
        if form == 'year_first':
            # "twenty-seven, oh three" / "veintisiete, cero tres"
            year = _pair_tokens(yy, 2, lang)
            year[-1] = _pause(year[-1])
            return year + _pair_tokens(mm, 0, lang, oh=True)
        if form == 'numeric_short':
            # "three twenty-seven" / "tres veintisiete": the month as one number
            return disambiguate([_t((ES_ONES if es else EN_ONES)[m], 0, 1)] + _pair_tokens(yy, 2, lang))
        # numeric: "oh eight twenty-eight" / "cero ocho veintiocho"
        return _pair_tokens(mm, 0, lang, oh=True) + _pair_tokens(yy, 2, lang)
    # full date, units: M M D D Y Y Y Y -> 0..7
    year_tokens = _year_tokens(y, lang)
    if form == 'month_name':
        if es:
            return ([_t(ES_ONES[d] if d < 30 else ' '.join(int_words(d, 'es')), 2, 3), _t('de', role='aux'),
                     _t(ES_MONTHS[m - 1], 0, 1), _t('de', role='aux')] + year_tokens)
        day = EN_ORDINAL.get(d) or (EN_TENS[d // 10] + '-' + EN_ORDINAL[d % 10])
        return [_t(EN_MONTHS[m - 1], 0, 1), _t(day, 2, 3)] + year_tokens
    if form == 'casual':
        # "March third, eighty-four": English, two-digit year, the century (units 4-5) never said
        day = EN_ORDINAL.get(d) or (EN_TENS[d // 10] + '-' + EN_ORDINAL[d % 10])
        return [_t(EN_MONTHS[m - 1], 0, 1), _t(day + ',', 2, 3)] + _pair_tokens(f'{y % 100:02d}', 6, 'en', oh=True)
    if form == 'digits':
        singles = [_single(c, i, lang) for i, c in enumerate(f'{m:02d}{d:02d}{y:04d}')]
        return [_pause(t) if i in (1, 3) else t for i, t in enumerate(singles)]
    # numeric: month and day as numbers (Spanish says the day first), then the year
    month = [_t(w, 0, 1) if w != 'y' else _t(w, role='aux') for w in int_words(m, lang)]
    day = [_t(w, 2, 3) if w != 'y' else _t(w, role='aux') for w in int_words(d, lang)]
    if es:
        return disambiguate(day + [_t('del', role='aux')] + month + [_t('del', role='aux')] + year_tokens)
    return disambiguate(month + day + year_tokens)


def _year_tokens(y: int, lang: str) -> List[Token]:
    if _lang(lang) == 'es':
        words = int_words(y, 'es')  # mil novecientos ochenta y dos
        out = []
        unit = 4
        for w in words:
            if w in ('y',):
                out.append(_t(w, role='aux'))
            elif w == 'mil' and y >= 2000:
                out.append(_t(w, role='aux'))
            else:
                out.append(_t(w, min(unit, 7)))
                unit += 1
        return out
    hi, lo = divmod(y, 100)
    if y >= 2000 and lo < 10:
        return [_t('two', 4), _t('thousand', 5, role='value')] + ([_t(EN_ONES[lo], 6, 7)] if lo else [])
    return _pair_tokens(f'{hi:02d}', 4, 'en') + _pair_tokens(f'{lo:02d}', 6, 'en', oh=True)


def text_tokens(text: str, form: str, lang: str, spell: Optional[str] = None) -> List[Token]:
    """Names and clinical phrases. ``spelled`` adds a spelling of ``spell`` (the surname)."""
    out = []
    for i, w in enumerate(text.split()):
        out.append(_t(w, i))
    if form == 'spelled' and spell:
        cue = ['that\'s'] if _lang(lang) == 'en' else ['se', 'escribe']
        out += [_t(c, role='cue') for c in cue]
        words = text.split()
        index = words.index(spell) if spell in words else len(words) - 1
        letters = unicodedata.normalize('NFD', spell.upper())
        letters = ''.join(c for c in letters if c.isalpha())
        for c in letters:
            out += [Token(t.text, (index,), 'value') for t in letter_tokens(c, index, 'letters', lang)]
    return out


def email_tokens(email: str, form: str, lang: str, rng: random.Random) -> List[Token]:
    user, domain = email.split('@')
    es = _lang(lang) == 'es'
    dot, at = ('punto', 'arroba') if es else ('dot', 'at')
    out: List[Token] = []
    parts = re.findall(r'[a-z]+|\d+', user)
    for i, p in enumerate(parts):
        if i:
            out.append(_t(dot, role='aux') if user[user.find(p) - 1] == '.' else _t('', role='aux'))
        if p.isdigit():
            out += [Token(w, (i,), 'value') for w in int_words(int(p), lang)]
        elif form == 'spelled':
            for c in p.upper():
                out += [Token(t.text, (i,), 'value') for t in letter_tokens(c, i, 'letters', lang)]
        else:
            out.append(_t(p, i))
    out = [t for t in out if t.text]
    out.append(_t(at, role='aux'))
    for j, p in enumerate(domain.split('.')):
        if j:
            out.append(_t(dot, role='aux'))
        out.append(_t(p, role='aux'))
    return out


def ip_tokens(ip: str, form: str, lang: str, rng: random.Random) -> List[Token]:
    out: List[Token] = []
    k = 0
    for j, octet in enumerate(ip.split('.')):
        if j:
            out.append(_t('punto' if _lang(lang) == 'es' else 'dot', role='aux'))
        if form == 'digits':
            out += [_single(c, k + i, lang) for i, c in enumerate(octet)]
        else:
            words = int_words(int(octet), lang)
            out += [_t(w, *range(k, k + len(octet))) if w not in ('y', 'hundred') else _t(w, role='aux') for w in words]
        k += len(octet)
    return out


def url_tokens(url: str, form: str, lang: str, rng: random.Random) -> List[Token]:
    host, _, path = url.partition('/')
    es = _lang(lang) == 'es'
    out = []
    for j, p in enumerate(host.split('.')):
        if j:
            out.append(_t('punto' if es else 'dot', role='aux'))
        out.append(_t(p, role='aux'))
    code = path.split('/')[-1]
    out += [_t('diagonal' if es else 'slash', role='aux'), _t('p', role='aux'), _t('diagonal' if es else 'slash', role='aux')]
    for i, c in enumerate(code.upper()):
        out += letter_tokens(c, i, 'letters', lang)
    return out


def address_tokens(number: str, street: str, form: str, lang: str, rng: random.Random) -> List[Token]:
    if form == 'digits':
        num = [_single(c, 0, lang) for c in number]
    elif form == 'full':
        num = [_t(w, 0) for w in int_words(int(number), lang)]
    else:  # pairs: "fourteen twenty"
        num = []
        for t in digits_tokens(number, (len(number),), 'pairs', lang, rng):
            num.append(Token(t.text, (0,) if t.units else (), t.role))
    num = [Token(t.text, (0,), 'value') if t.role == 'value' else t for t in num]
    return num + [_t(w, 1 + i) for i, w in enumerate(street.split())]


# ------------------------------------------------------------- spoken words back to values

def _norm(word: str) -> str:
    w = unicodedata.normalize('NFD', word.lower())
    w = ''.join(c for c in w if unicodedata.category(c) != 'Mn')
    return re.sub(r"[^a-z0-9\-']", '', w)


_EN_ONES = {w: i for i, w in enumerate(EN_ONES)}
_ES_ONES = {_norm(w): i for i, w in enumerate(ES_ONES)}
_TENS = {w: i * 10 for i, w in enumerate(EN_TENS) if w} | {_norm(w): i * 10 for i, w in enumerate(ES_TENS) if w}
_ES_HUNDREDS = {_norm(w): i * 100 for i, w in enumerate(ES_HUNDREDS) if w} | {'cien': 100}
_SMALL = {**_EN_ONES, **_ES_ONES, 'oh': 0, 'zero': 0, 'un': 1, 'una': 1}
_REPEAT = {'double': 2, 'doble': 2, 'triple': 3}
_EN_MONTH_NUM = {m.lower(): i + 1 for i, m in enumerate(EN_MONTHS)}
_ES_MONTH_NUM = {m: i + 1 for i, m in enumerate(ES_MONTHS)}
_ORDINAL_NUM = {v: k for k, v in EN_ORDINAL.items()}


def _word_value(w: str) -> Optional[int]:
    if w in _SMALL:
        return _SMALL[w]
    if w in _TENS:
        return _TENS[w]
    if '-' in w:
        a, _, b = w.partition('-')
        if a in _TENS and b in _EN_ONES and _EN_ONES[b] < 10:
            return _TENS[a] + _EN_ONES[b]
        if a in _TENS and b in _ORDINAL_NUM and _ORDINAL_NUM[b] < 10:
            return _TENS[a] + _ORDINAL_NUM[b]
    if w in _ORDINAL_NUM:
        return _ORDINAL_NUM[w]
    return None


def spoken_to_digits(words: Iterable[str]) -> str:
    """Read the digits a run of words says, in English, Spanish or a mix of both.

    Numerals pass through ("4111-1111" -> "41111111"); number words are combined the way a
    listener would hear them ("forty one" -> 41, "cuarenta y uno" -> 41, "ciento doce" ->
    112, "double four" -> 44, "nineteen eighty-two" -> 1982); months become their number.
    """
    out: List[str] = []
    pending: Optional[int] = None  # a number still waiting for a multiplier or a tail
    kind = ''                      # unit | tens | hundreds | thousands
    repeat = 1

    def flush():
        nonlocal pending, kind
        if pending is not None:
            out.append(str(pending))
        pending, kind = None, ''

    def handle(piece: str) -> None:
        nonlocal pending, kind, repeat
        w = _norm(piece)
        bare = piece.strip('.,;:!?')
        if bare and re.fullmatch(r'[\d\-.,()+$]+', bare) and re.search(r'\d', bare):
            flush()
            digits = re.sub(r'\D', '', bare)
            out.append(digits * repeat if repeat > 1 and len(digits) == 1 else digits)
            repeat = 1
            return
        if w in _REPEAT:
            flush()
            repeat = _REPEAT[w]
            return
        if w == 'y' and kind in ('tens', 'hundreds', 'thousands'):
            return
        if w in ('hundred', 'cientos'):
            if kind == 'unit':
                pending, kind = pending * 100, 'hundreds'
            return
        if w in ('mil', 'thousand'):
            pending, kind = (pending if pending is not None else 1) * 1000, 'thousands'
            return
        if w in _EN_MONTH_NUM or w in _ES_MONTH_NUM:
            flush()
            out.append(f'{(_EN_MONTH_NUM.get(w) or _ES_MONTH_NUM.get(w)):02d}')
            return
        if w in _ES_HUNDREDS:
            if kind == 'thousands':
                pending, kind = pending + _ES_HUNDREDS[w], 'hundreds'
            else:
                flush()
                pending, kind = _ES_HUNDREDS[w], 'hundreds'
            return
        v = _word_value(w)
        if v is None:
            flush()
            repeat = 1
            return
        if repeat > 1 and v < 10:
            flush()
            out.append(str(v) * repeat)
            repeat = 1
            return
        if kind in ('hundreds', 'thousands') and 0 < v < 100 and pending % 100 == 0:
            if v >= 20 and v % 10 == 0:
                pending, kind = pending + v, 'tens'
            else:
                pending += v
                flush()
            return
        if kind == 'tens' and 0 < v < 10 and pending % 10 == 0:
            pending += v
            flush()
            return
        flush()
        if 20 <= v < 100 and v % 10 == 0:
            pending, kind = v, 'tens'
        elif v < 10:
            pending, kind = v, 'unit'
        else:
            out.append(str(v))

    for raw in words:
        for piece in re.split(r'[\s/]+', raw):
            if piece:
                # Recognisers write digit pairs joined ("six-seven", "oh-four", "seis-siete"): read the parts.
                # A hyphenated number word ("ninety-five", "forty-seven") stays one word.
                if '-' in piece and not re.search(r'\d', piece) and _word_value(_norm(piece)) is None:
                    for part in piece.strip('.,;:?!').split('-'):
                        if part:
                            handle(part)
                else:
                    handle(piece)
                if piece[-1] in ',.;:?!':   # a pause ends the number being said
                    flush()
                    repeat = 1
    flush()
    return ''.join(out)


_LETTER_WORDS = ({_norm(v): k for k, v in ES_LETTERS.items() if ' ' not in v and k != 'Ñ'}
                 | {_norm(v): k for k, v in NATO.items()} | {'doble ve': 'W', 'doble u': 'W', 'uve': 'V',
                                                             'i griega': 'Y'})


def _is_number_word(w: str) -> bool:
    return ((_word_value(w) is not None or w in _ES_HUNDREDS or w in ('hundred', 'mil', 'thousand'))
            and w not in ('o', 'e', 'i', 'u', 'a'))


def spoken_to_chars(words: Sequence[str]) -> str:
    """Read letters and digits back from a spelled run: "eme de mamá", "M as in Mary", "Mike", "4"."""
    out: List[str] = []
    ws = [w for w in words if w]
    i = 0
    while i < len(ws):
        raw = ws[i]
        bare = raw.strip('.,;:!?')
        w = _norm(raw)
        nxt = _norm(ws[i + 1]) if i + 1 < len(ws) else ''
        pair = f'{w} {nxt}'
        if pair in ('doble ve', 'doble u', 'double u', 'i griega'):
            out.append('W' if pair != 'i griega' else 'Y')
            i += 2
            continue
        # "de mamá" / "as in Mary" only confirm the letter just said: skip them
        if out and w == 'de' and nxt[:1].upper() == out[-1][-1:]:
            i += 2
            continue
        if out and w == 'as' and nxt == 'in':
            i += 3
            continue
        if re.fullmatch(r'[A-Za-z0-9]{2,}', bare) and any(c.isdigit() for c in bare):
            out.append(bare.upper())
        elif len(bare) == 1 and bare.isalpha():
            out.append(bare.upper())
        elif _is_number_word(w) or re.fullmatch(r'\d+', bare):
            j = i
            while j < len(ws) and (_is_number_word(_norm(ws[j])) or re.fullmatch(r'\d+', ws[j].strip('.,;:!?'))
                                   or (ws[j] == 'y' and j + 1 < len(ws) and _is_number_word(_norm(ws[j + 1])))):
                j += 1
            out.append(spoken_to_digits(ws[i:j]))
            i = j
            continue
        elif w in _LETTER_WORDS:
            out.append(_LETTER_WORDS[w])
        i += 1
    return ''.join(out)


def normalize_word(word: str) -> str:
    return _norm(word).strip("-'")


def mention_reading(tokens: Sequence[dict], gold: str, kind: str):
    """What a perfect transcript of a mention would say, mapped back to the value's units.

    Returns ``(reading, unit_of, implied)``: ``unit_of[k]`` is the value unit that character
    ``k`` of the reading expresses (or -1); ``implied`` maps units the words reveal without
    saying them ("tres" for month 03, "doscientos" for 2-0-0) to the other units of the same
    word. Units are taken in SPOKEN order, so a day-first Spanish date lines up.
    """
    spoken_tokens = [t for t in tokens if t.get('role') not in ('wrong', 'cue', 'filler', 'semantic')]
    texts = [t['text'].strip('<>') for t in spoken_tokens]
    reading = spoken_to_digits(texts) if kind == 'digits' else spoken_to_chars(texts).upper()
    order: List[int] = []
    for t in spoken_tokens:
        for u in t.get('units', []):
            if u not in order:
                order.append(u)
    sub = ''.join(gold[u] for u in order)
    unit_of = [-1] * len(reading)
    for i, j in lcs_pairs(sub, reading):
        unit_of[j] = order[i]
    said = {u for u in unit_of if u >= 0}
    implied: Dict[int, List[int]] = {}
    for t in spoken_tokens:
        for u in t.get('units', []):
            if u not in said:
                implied.setdefault(u, [x for x in t.get('units', []) if x != u and x in said])
    return reading, unit_of, implied


def lcs_pairs(gold: str, seen: str) -> List[Tuple[int, int]]:
    """(gold index, seen index) pairs of a longest common subsequence."""
    n, m = len(gold), len(seen)
    if not n or not m:
        return []
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            dp[i][j] = dp[i + 1][j + 1] + 1 if gold[i] == seen[j] else max(dp[i + 1][j], dp[i][j + 1])
    i = j = 0
    out = []
    while i < n and j < m:
        if gold[i] == seen[j]:
            out.append((i, j))
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    return out
