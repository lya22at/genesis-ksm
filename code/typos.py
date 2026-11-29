#!/usr/bin/env python3
"""Опечатки в названиях товаров: подсказка «похоже, вы имели в виду…» без нейросети.

Слово из вопроса, которого нет в прайсе, сравнивается со словами из названий товаров
(стандартный модуль difflib). Если нашлось очень похожее, вопрос читается с исправлением,
и в ответе прямо сказано, что именно исправлено. Работает только в окне помощника на экране:
на ответы закрытого прогона и на автоответ в мессенджерах не влияет.
"""
import difflib, re

import assistant

LOOKALIKE = str.maketrans('aceopxykmtbh', 'асеорхукмтвн')   # латинские буквы, похожие на русские
CUTOFF = 0.8
MIN_LEN = 5


def _words(kb):
    """Слова из названий товаров прайса: длиной от MIN_LEN, только буквы."""
    out = set()
    for x in kb.items:
        for w in re.findall(r'[а-я]+', x['it']['название'].lower().replace('ё', 'е')):
            if len(w) >= MIN_LEN:
                out.add(w)
    return sorted(out)


def suggest(kb, q):
    """Возвращает (исправленный вопрос, [(как написано, как прочитано)]) или None."""
    vocab = _words(kb)
    known = {assistant.stem(w) for w in vocab} | assistant.VOCAB_ST
    fixes, text = [], q
    for w in re.findall(r'[A-Za-zА-Яа-яЁё]+', q):
        low = w.lower().replace('ё', 'е')
        if re.search(r'[а-я]', low):
            low = low.translate(LOOKALIKE)
        if len(low) < MIN_LEN or not re.fullmatch(r'[а-я]+', low):
            continue
        if assistant.stem(low) in known:
            good = low if low != w.lower().replace('ё', 'е') else None     # слово верное, но набрано с латинскими буквами
        else:
            m = difflib.get_close_matches(low, vocab, n=1, cutoff=CUTOFF)
            good = m[0] if m and m[0] != low else None
        if good:
            fixes.append((w, good))
            text = re.sub(r'(?<![A-Za-zА-Яа-яЁё])' + re.escape(w) + r'(?![A-Za-zА-Яа-яЁё])', good, text, count=1)
    return (text, fixes) if fixes else None
