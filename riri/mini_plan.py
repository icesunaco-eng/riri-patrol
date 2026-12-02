"""Deciding where みに works and whether a continuation may resume.  Not wired in yet.

Design: みに wake design v1.0 (Notion), 4-1-3 / 4-2 / 4-3.

* ``find_case``: みに's (B) rule.  The 32-hex page ID at the end of the
  案件ページ URL is matched against the 「NotionページID:」/「受付別名ID:」 lines
  of ``案件/*/AGENTS.md`` and ``独立監視/*/AGENTS.md``, counted per folder.
* ``workplace``: the six-row table of 4-2, first match wins.
* ``materials_changed``: the freshness check right before launch (X4).
* ``continuation_check``: the six checks of 4-3 for resuming a conversation.
"""
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit

from .compose import NOTION_PAGE_HOSTS
from .mini_run import end_evidence_counts, read_plain

# A case folder's AGENTS.md is read for its page IDs.  At stage 2 みに can write its case folder,
# so a FIFO, a link or a huge file there must not stop or flood the reader.
CASE_AGENTS_LIMIT = 1024 * 1024

# A page ID is a whole hex run: 32 hex digits, or the 8-4-4-4-12 form.  A longer run is no page ID
# (💚20261201-1, 指摘1: a 33rd digit used to be dropped silently and the rest taken as an ID).
_PAGE_ID_RE = re.compile(r'(?<![0-9a-fA-F])([0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-'
                         r'[0-9a-fA-F]{4}-[0-9a-fA-F]{12})(?![0-9a-fA-F])')
_PAGE_PATH_TAIL = re.compile(rf'(?:.+-)?{_PAGE_ID_RE.pattern}')


def page_id_of(url):
    """The normalized ID from a Notion URL, a path, or a bare ID."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if (parts.scheme or parts.netloc) and (parts.scheme != 'https' or parts.netloc.lower() not in NOTION_PAGE_HOSTS):
        return None
    tail = parts.path.rstrip('/').rsplit('/', 1)[-1]
    match = _PAGE_PATH_TAIL.fullmatch(tail)
    return match[1].replace('-', '').lower() if match else None


PAGE_FIELD_NO_ID = '案件ページのIDが読めない'
PAGE_FIELD_MANY = '案件ページの欄に違うページIDが2つ以上ある'
PAGE_FIELD_EXTRA_URL = '案件ページの欄に、ページIDのないURLがある'

# Brackets, whitespace and prose separators end a URL. In a query or fragment, an ASCII
# comma or semicolon stays in the URL unless another absolute URL begins immediately after it.
_FIELD_URL_END = r'\s<>\[\]［］（）()〈〉「」『』、。，／；｜|'
_URL_SCHEME = r'[a-z][a-z0-9+.-]*://'
URL_TOKEN = rf'{_URL_SCHEME}[^{_FIELD_URL_END},;?#]*(?:[?#](?:[^{_FIELD_URL_END},;]|[,;](?!{_URL_SCHEME}))*)?'
_FIELD_URL_RE = re.compile(URL_TOKEN, re.IGNORECASE)


def _norm(found):
    return {m.replace('-', '').lower() for m in found}


def page_field_id(field):
    """``(page_id, None)`` when the 案件ページ field names exactly one page, else ``(None, problem)``.

    Stage 1 fix B (2026-11-29, あいす's review 💚20261129-3): the same page written twice (another
    host, with hyphens) is one page; two distinct IDs, or a URL with no page ID beside the page,
    name no page (the other pages belong in 「使うもの」).

    💚20261201-8 (指摘2・3): read each Notion URL's path and ignore its query and fragment.
    IDs written outside URLs count too. The page lookup and case match use the same result."""
    if not isinstance(field, str):
        return None, PAGE_FIELD_NO_ID
    ids, bare_url = set(), False
    for m in _FIELD_URL_RE.finditer(field):
        path_id = page_id_of(m.group(0))
        if path_id is None:
            bare_url = True
            continue
        ids.add(path_id)
    ids |= _norm(_PAGE_ID_RE.findall(_FIELD_URL_RE.sub(' ', field)))
    if len(ids) > 1:
        return None, PAGE_FIELD_MANY
    if bare_url and ids:
        return None, PAGE_FIELD_EXTRA_URL
    if not ids:
        return None, PAGE_FIELD_NO_ID
    return ids.pop(), None


def page_field_problem(field):
    """Why the 案件ページ field names no single page, or None (see ``page_field_id``)."""
    return page_field_id(field)[1]


_CASE_ID_LINE = re.compile(r'^\s*(?:[-*・]\s*)?(?:NotionページID|受付別名ID)\s*[:：]\s*(.+?)\s*$')
_DECLARED_ID = re.compile(rf'(?P<quote>`?){_PAGE_ID_RE.pattern}(?P=quote)(?=\s|[（(]|$)')


def _case_ids(text):
    ids = set()
    for line in text.splitlines():
        entry = _CASE_ID_LINE.match(line)
        if entry:
            # A backticked or bare ID can be followed by a note with other references.
            declared = _DECLARED_ID.match(entry[1])
            page_id = declared[2].replace('-', '').lower() if declared else page_field_id(entry[1])[0]
            if page_id:
                ids.add(page_id)
    return ids


def find_case(mini_dir, page_url):
    """Returns ``{'kind': 'one'|'none'|'many'|'unreadable', 'folder': Path|None, 'reason': str}``."""
    target, problem = page_field_id(page_url)
    if problem:
        return {'kind': 'none', 'folder': None, 'reason': problem}
    hits = []
    try:
        for group in ('案件', '独立監視'):
            base = Path(mini_dir) / group
            try:
                base_mode = base.lstat().st_mode
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(base_mode):
                raise NotADirectoryError(base)
            for folder in base.iterdir():
                try:
                    mode = folder.lstat().st_mode
                except FileNotFoundError:
                    continue
                if stat.S_ISLNK(mode):
                    raise OSError('case directory is a symlink')
                if not stat.S_ISDIR(mode):
                    continue
                data, problem = read_plain(folder / 'AGENTS.md', CASE_AGENTS_LIMIT, owner_only=False)
                if problem == 'missing':
                    continue
                if problem:
                    raise OSError(problem)
                if target in _case_ids(data.decode('utf-8')):
                    hits.append(folder)
    except (OSError, UnicodeDecodeError):
        return {'kind': 'unreadable', 'folder': None, 'reason': '案件フォルダーか AGENTS.md にリンクまたは読めないものがある'}
    if len(hits) == 1:
        return {'kind': 'one', 'folder': hits[0], 'reason': ''}
    if not hits:
        return {'kind': 'none', 'folder': None, 'reason': '一致する案件がない'}
    return {'kind': 'many', 'folder': None, 'reason': '一致する案件が2つ以上ある'}


# 2026-12-02 たかむね決定（💚20261202-4・-5 で、依頼文が指した のあ のクローンと記録のフォルダーを、
# みにが「この run の閲覧範囲外」として読まずに止まった）：依頼文の「手順」「使うもの」に書かれた絶対パスも
# 読む対象に入れる。条件は、ホームの下に実在すること（リンクの先も同じ条件）、ホームそのもの・ホーム直下の
# 隠しフォルダー（~/.codex・~/.codex-riri・~/.ssh・~/.config など）・~/Library・~/ヒロインズ㊙️・.env と
# 名の付くもの・りりの state と .env・run の置き場ではないこと。読むだけで、書ける場所には決して入れない。
# サンドボックスは変えない（同じ日 たかむね決定「今は変えない」）。
REQUEST_PATH_FIELDS = ('手順', '使うもの')
REQUEST_READ_LIMIT = 8
_PATH_STOP = r'\s（）()「」『』【】〈〉《》<>、。，,：:；;"\'`|'
# A path starts at "/" or "~/" that does not continue an ASCII word, a URL or another path
# ("https://…", "main/fix" and "apps/store" are not paths; Japanese right before "/" is allowed,
# as in 「クローン/…」 right before a home path).  A name with single spaces ("WAIKIKI COFFEE") is taken only when the
# longer place exists (_with_spaces), so 「~/a と ~/b」 stays two places.
_REQUEST_PATH = re.compile(r'(?<![A-Za-z0-9_/:.~\-])(~?/[^' + _PATH_STOP + r']+)')
_NEXT_WORD = re.compile(r' ([^' + _PATH_STOP + r']+)')
SPACE_WORDS_LIMIT = 4
_UNPRINTABLE = re.compile('[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff\ud800-\udfff]')
SECRET_NAMES = ('ヒロインズ㊙️',)


def _inside(path, root):
    return path == root or path.startswith(root.rstrip('/') + '/')


def _named_problem(path, homes):
    """Rules on the names in ``path`` alone (as written or resolved)."""
    parts = Path(path).parts
    if any(part in SECRET_NAMES or part.startswith('.env') for part in parts):
        return '秘密の場所'
    for home in homes:
        if path == home:
            return 'ホームそのもの'
        if _inside(path, home):
            top = Path(path).relative_to(home).parts[0]
            if top.startswith('.'):
                return '隠しフォルダー'
            if top == 'Library':
                return '秘密の場所'
    return ''


def _request_path_problem(path, real, home_real, homes, excluded):
    """Why a place may not be read, or ''.  ``path`` is as written (made absolute), ``real`` resolved."""
    problem = _named_problem(path, homes) or _named_problem(real, homes)
    if problem:
        return problem
    if not _inside(real, home_real):
        return 'ホームの外'
    if any(_inside(real, root) for root in excluded):
        return '秘密の場所'
    return ''


def _with_spaces(value, end, path_of):
    """The words after a path that make, with single spaces, a longer place that exists.
    Returns the extra text ('' if none)."""
    words, pos = [], end
    while len(words) < SPACE_WORDS_LIMIT:
        match = _NEXT_WORD.match(value, pos)
        if not match or match.group(1).startswith(('/', '~/')):
            break
        words.append(match.group(0))
        pos = match.end()
    for count in range(len(words), 0, -1):
        extra = ''.join(words[:count])
        if os.path.lexists(path_of(value[:end] + extra)):
            return extra
    return ''


def request_read_targets(fields, *, home, excluded=()):
    """Places the request names in 「手順」「使うもの」 that a stage-1 run may read.

    Returns ``(targets, skipped)``: ``targets`` are real paths (str) in the order written, without
    duplicates; ``skipped`` are short notes ``'<path>（<reason>）'`` for paths left out.  ``excluded``
    are more places never read (Riri's state and .env, the run base, the dedicated Codex home).
    """
    home_real = os.path.realpath(home)
    homes = sorted({home_real, os.path.normpath(os.path.abspath(home))})
    excluded = [os.path.realpath(p) for p in excluded if p]
    targets, skipped, seen = [], [], set()

    def skip(note):
        if note not in skipped:
            skipped.append(note)

    for name in REQUEST_PATH_FIELDS:
        value = fields.get(name) if isinstance(fields, dict) else None
        if not isinstance(value, str):
            continue
        pos = 0
        while True:
            match = _REQUEST_PATH.search(value, pos)
            if not match:
                break
            start = match.start(1)

            def path_of(text, start=start):
                cand = text[start:].rstrip('.')
                return os.path.normpath(os.path.join(home_real, cand[2:]) if cand.startswith('~/') else cand)

            extra = _with_spaces(value, match.end(1), path_of)
            pos = match.end(1) + len(extra)
            cand = (match.group(1) + extra).rstrip('.')
            if _UNPRINTABLE.search(cand):
                skip('（使えない文字を含む場所）')
                continue
            if cand in ('', '/', '~', '~/'):
                continue
            path = path_of(value[:pos])
            real = os.path.realpath(path)
            exists = os.path.lexists(path)
            looks_home = cand.startswith('~/') or any(_inside(path, h) for h in homes)
            # Names first: a secret or hidden place is never read, whether it exists or not.
            problem = _named_problem(path, homes) or (_request_path_problem(path, real, home_real, homes, excluded)
                                                      if exists else '')
            if problem:
                if exists or looks_home:
                    skip(cand + '（' + problem + '）')
                continue
            if not exists:
                # Only a place that looks like one under the home folder is worth a note
                # (a stray "/" in the prose is not).
                if looks_home:
                    skip(cand + '（ない）')
                continue
            if real in seen:
                continue
            if len(targets) >= REQUEST_READ_LIMIT:
                skip(cand + '（' + str(REQUEST_READ_LIMIT) + 'か所を超えた）')
                continue
            seen.add(real)
            targets.append(real)
    return targets, skipped


def workplace(*, always_ok, case, stage, write_ok, case_folder_real, write_roots, targets, request_reads=()):
    """The 4-2 table.  Returns the row number, read targets, write places and kind.

    ``always_ok``: every always-required material was read.
    ``case``: result of ``find_case``.  ``write_ok``: the write-work materials are complete.
    ``targets``: real paths of the work targets named by the case's AGENTS.md.
    ``request_reads``: real paths named by the request (``request_read_targets``).  They are only
    ever read: never a write place, at any stage (2026-12-02 たかむね決定).
    """
    roots = {os.path.realpath(r) for r in write_roots}

    def under(path):
        real = os.path.realpath(path)
        return any(real == r or real.startswith(r.rstrip('/') + '/') for r in roots)

    def reads(folder):
        out, seen = [], set()
        for path in [folder] + list(targets) + list(request_reads):
            real = os.path.realpath(path)
            if real not in seen:
                seen.add(real)
                out.append(path)
        return out

    if not always_ok:
        folder = case['folder'] if case.get('kind') == 'one' else None
        return {'row': 1, 'read': [folder] if folder else [], 'write': [], 'kind': '報告だけ', 'reason': '必須の資料が欠けた'}
    if case.get('kind') != 'one':
        return {'row': 2, 'read': [], 'write': [], 'kind': '報告だけ', 'reason': case.get('reason', '')}
    folder = case['folder']
    if stage == 1:
        return {'row': 3, 'read': reads(folder), 'write': [], 'kind': '通常（読むだけ）', 'reason': ''}
    if stage == 2 and write_ok and under(case_folder_real):
        allowed = [t for t in targets if under(t)]
        blocked = [t for t in targets if not under(t)]
        return {'row': 4, 'read': reads(folder), 'write': [case_folder_real] + allowed,
                'kind': '通常', 'reason': '', 'blocked_targets': blocked}
    if stage == 2:
        why = '資料不足' if not write_ok else '許可外'
        return {'row': 5, 'read': reads(folder), 'write': [], 'kind': '報告だけ', 'reason': why}
    return {'row': 6, 'read': [], 'write': [], 'kind': '報告だけ', 'reason': '判定不能'}


def materials_changed(fixed, fresh):
    """Names whose hash differs (or that disappeared) right before launch (X4)."""
    changed = [name for name, digest in fixed.items() if fresh.get(name) != digest]
    return sorted(changed + [name for name in fresh if name not in fixed])


def continuation_check(*, original, block_count, block_hash, writer_ok, now_plan, consumed, block_id):
    """The six checks of 4-3.  Returns (ok, reason)."""
    if not original or not original.get('thread_id') or not end_evidence_counts(original):
        return False, '元の run に会話IDと終了の証拠がない（新しい依頼IDで出し直す）'
    if original.get('original_hash_now') != original.get('normalized_hash'):
        return False, '元の依頼が書き換わった'
    if block_count != 1:
        return False, '続きのブロックが1つではない'
    if not block_hash:
        return False, '続きの本文を固定できない'
    if not writer_ok:
        return False, '続きを書いた人が元の依頼した子・たかむねに決まらない（P2）'
    for key in ('read', 'write', 'row', 'stage', 'fingerprint'):
        if now_plan.get(key) != original.get('plan', {}).get(key):
            return False, f'元と違う：{key}'
    if (original.get('request_id'), block_id) in consumed:
        return False, 'この続きはもう処理した'
    return True, ''
