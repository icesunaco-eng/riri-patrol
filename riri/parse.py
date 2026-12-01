"""Conservative parsing of the supported Notion block formats. No execution."""
import hashlib
import re

from .errors import RequestIncomplete, StatusMissing
from .models import Request, Report, RECIPIENTS
from .work_urls import URL_FIELDS, supplied_work_url

ID_PATTERN = r'(?:🤍|💚|💙|🩵|❤️|💛|🧡|💜|🩷)[0-9]{8}-[0-9]+'
ID_RE = re.compile(ID_PATTERN)
FIELDS = {'依頼ID', '依頼した子', '宛先', '状態', '案件ページ', 'GitHubプロジェクト',
          'やること', '手順', '使うもの', 'やってはいけないこと', '期待する結果',
          '期限・実行タイミング', '報告先', 'うまくいかないとき', '報告した子', '結果',
          'やったこと', '証拠', 'できなかったこと・未確認', 'ブロッカー', '次にやること'}
MULTILINE = {'手順', 'やったこと', '証拠', 'できなかったこと・未確認', 'ブロッカー',
             '次にやること', 'やってはいけないこと', '期待する結果', '使うもの'}
REPORT_NUMBERED_STEP_RE = re.compile(r'^\s*[0-9０-９]+(?:[.)](?:\s|$)|[．）])')


def normalize_key(key):
    return re.sub(r'\s+', '', re.split(r'[（(]', key, maxsplit=1)[0])


def block_text(block):
    kind = block.get('type', '')
    return ''.join(x.get('plain_text', x.get('text', {}).get('content', ''))
                   for x in block.get(kind, {}).get('rich_text', []))


STATUS_LINE_RE = re.compile(r'^([ \t　]*状態[ \t　]*[：:][ \t　]*)([^\r\n]*)(\r?)$', re.MULTILINE)


def _status_lines_before_project_page(text):
    end = re.search(r'^\s*案件ページ', text, re.MULTILINE)
    if not end:
        return None  # no 案件ページ line: keep the old whole-text rule
    return list(STATUS_LINE_RE.finditer(text[:end.start()]))


def locate_status_line(text):
    """P3: the request's status field is the only 状態 line before the 案件ページ line.

    Without a 案件ページ line the whole text is searched.  Later 状態 lines (for
    example inside evidence) are body text, not the status field.
    """
    end = re.search(r'^\s*案件ページ', text, re.MULTILINE)
    head = text[:end.start()] if end else text
    matches = list(STATUS_LINE_RE.finditer(head))
    if len(matches) != 1:
        raise StatusMissing('状態の行を一意に特定できません')
    return matches[0]


def fields_from_text(text, *, report=False):
    fields, active = {}, None
    status_start = None
    if text.lstrip().startswith('【りりへの依頼】'):
        try:
            status_start = locate_status_line(text).start()
        except StatusMissing:
            if _status_lines_before_project_page(text) == []:
                # P3: never take the status from body text.  Two or more
                # candidates fall through to the duplicate-field check below.
                status_start = -1
    offset = 0
    for line in text.splitlines(keepends=True):
        line_start, offset = offset, offset + len(line)
        line = line.splitlines()[0] if line.strip('\r\n') else ''
        # Bullets and numbered steps can contain colons within a report summary.
        if report and active == 'やったこと' and (line.lstrip().startswith('・') or REPORT_NUMBERED_STEP_RE.match(line)):
            fields[active] += '\n' + line
            continue
        pair = re.match(r'^\s*([^：:]+)[：:](.*)$', line)
        key = normalize_key(pair[1]) if pair else None
        if key == '状態' and status_start is not None and line_start != status_start:
            key = None
            if active in MULTILINE:
                fields[active] += '\n' + line
            continue
        if key in FIELDS:
            if key in fields:
                raise RequestIncomplete('項目が重複しています')
            fields[key] = pair[2].strip()
            active = key
        elif (pair and not re.match(r'^\s*(?:[0-9]+[.)]|[-*•]|https?://)', line)) or re.match(r'^\d{4}-\d{2}-\d{2}\s.*見回り', line):
            active = None  # old log lines are not instructions
        elif active in MULTILINE:
            fields[active] += '\n' + line
    return {k: v.lstrip('\n').rstrip() if report and k == 'やったこと' else v.strip() for k, v in fields.items()}


def _candidates(blocks, kinds):
    excluded_level = None
    for block in blocks:
        if block.get('in_trash') or block.get('archived'):
            continue
        kind, text = block.get('type', ''), block_text(block)
        if kind.startswith('heading_'):
            level = int(kind[-1])
            if excluded_level is not None and level <= excluded_level:
                excluded_level = None
            if re.search(r'記入例|ひな型|雛形|テンプレート|コピー用', text):
                excluded_level = level if excluded_level is None else min(level, excluded_level)
            continue
        if excluded_level is None and kind in kinds:
            yield block, text


def _recipients(fields):
    if '宛先' in fields:
        names = [x for x in re.split(r'[@＠\s、,／/]+', fields['宛先']) if x]
        # Unknown names remain present so validation cannot silently drop a recipient.
        return list(dict.fromkeys(names)), '欄'
    text = fields.get('やること', '') + '\n' + fields.get('手順', '')
    # URLs (including credentials, path/query @ signs) are data, not recipients.
    text = re.sub(r'https?://[^\s<>「」（）、，]+', ' ', text, flags=re.I)
    # Do not treat ordinary email addresses as recipient declarations.
    text = re.sub(r'[A-Za-z0-9_.+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', ' ', text)
    # Preserve unknown mention tokens too: validate_request rejects the entire
    # request instead of silently dispatching only to the recognized subset.
    names = re.findall(r'(?<![A-Za-z0-9_.+-])[@＠]([^\s、，,／/：:。！？!?（）()「」『』<>]+)', text)
    return list(dict.fromkeys(names)), '@名前'


def parse_requests(blocks):
    out = []
    for block, text in _candidates(blocks, {'code'}):
        if not text.lstrip().startswith('【りりへの依頼】'):
            continue
        fields = fields_from_text(text)
        request_id = fields.get('依頼ID', '')
        if not request_id or 'YYYYMMDD' in request_id:
            continue
        if re.search(r'記入例|コピー用ひな型', text.splitlines()[0]):
            continue
        names, source = _recipients(fields)
        req = Request(id=request_id, requester=fields.get('依頼した子', ''),
                      recipients=names, recipients_source=source,
                      status=fields.get('状態', ''), block_id=block['id'], text=text,
                      fields=fields, block_type='code')
        _remember_links(block['id'], text, block_links(block), block_linked_text(block), block_has_non_text(block))
        out.append(req)
    return out


def mention_value(mention):
    """The value object of a mention, or {} (a type that is not a string is no mention type)."""
    kind = mention.get('type') if isinstance(mention, dict) else None
    value = mention.get(kind) if isinstance(kind, str) else None
    return value if isinstance(value, dict) else {}


# The link targets of the request blocks this process read, by (block ID, text).  Not on
# Request itself, so the saved snapshots and every copy of a request stay as they are.
_LINKS = {}


def _remember_links(block_id, text, links, linked, non_text=False):
    if len(_LINKS) > 2000:
        _LINKS.clear()
    _LINKS[(block_id, text)] = (links, linked, non_text)


def request_has_non_text(block_id, text):
    """True when that request block has rich text other than plain text (a mention, an
    equation): its 状態 line cannot be written (notion.StatusUnsupported), or None when it was
    not read here."""
    found = _LINKS.get((block_id, text))
    return found[2] if found is not None else None


def block_has_non_text(block):
    """The writer's own test (notion.set_status): an item that is not plain text."""
    kind = block.get('type', '')
    items = (block.get(kind) or {}).get('rich_text', []) if isinstance(block.get(kind), dict) else []
    return any(not isinstance(x, dict) or x.get('type', 'text') != 'text'
               or not isinstance((x.get('text') or {}).get('content') if isinstance(x.get('text'), dict) else None, str)
               for x in (items if isinstance(items, list) else []))


def request_links(block_id, text):
    """The link and mention targets of a request block read by ``parse_requests`` in this
    process with exactly this text, or None when it was not read here."""
    found = _LINKS.get((block_id, text))
    return list(found[0]) if found is not None else None


def request_linked_text(block_id, text):
    """The text of that request block with the target of each link and page mention written
    after its words as 〈target〉 (``block_linked_text``), or None when it was not read here."""
    found = _LINKS.get((block_id, text))
    return found[1] if found is not None else None


def block_linked_text(block):
    """The block's text with 〈target〉 after the words of each link and each page or database
    mention (same kind as re-review 💚20261125-16 T4): a 使うもの written as a mention shows
    only the page's title in the plain text, so its page is found only here."""
    kind = block.get('type', '')
    items = (block.get(kind) or {}).get('rich_text', []) if isinstance(block.get(kind), dict) else []
    out = []
    for x in items if isinstance(items, list) else []:
        if not isinstance(x, dict):
            continue
        body = x.get('text') if isinstance(x.get('text'), dict) else {}
        words = x.get('plain_text') if isinstance(x.get('plain_text'), str) else str(body.get('content', ''))
        target = x.get('href') if isinstance(x.get('href'), str) else None
        if target is None and isinstance(body.get('link'), dict) and isinstance(body['link'].get('url'), str):
            target = body['link']['url']
        linked = isinstance(x.get('href'), str) or isinstance(body.get('link'), dict)
        mention = x.get('mention') if isinstance(x.get('mention'), dict) else None
        if mention and mention.get('type') in ('page', 'database', 'link_preview', 'link_mention'):
            linked = True
            value = mention_value(mention)
            value = value if isinstance(value, dict) else {}
            target = value.get('id') or value.get('url') or target
        # Re-review 💚20261125-20 U5: a link or mention whose target is empty is marked 〈〉, so it
        # is an unknown target (a missing material in 使うもの), never "no link".
        out.append(words + ('〈' + str(target or '').replace('〈', '').replace('〉', '') + '〉' if linked else ''))
    return ''.join(out)


def block_links(block):
    """The link and mention targets of a block's rich text, in order, as [words, target]
    (re-review 💚20261125-16 T4).  The plain text shows only the words, so a target changed
    under the same words is seen only here."""
    kind = block.get('type', '')
    items = (block.get(kind) or {}).get('rich_text', []) if isinstance(block.get(kind), dict) else []
    out = []
    for x in items if isinstance(items, list) else []:
        if not isinstance(x, dict):
            continue
        body = x.get('text') if isinstance(x.get('text'), dict) else {}
        words = x.get('plain_text') if isinstance(x.get('plain_text'), str) else str(body.get('content', ''))
        target = x.get('href') if isinstance(x.get('href'), str) else None
        if target is None and isinstance(body.get('link'), dict) and isinstance(body['link'].get('url'), str):
            target = body['link']['url']
        mention = x.get('mention') if isinstance(x.get('mention'), dict) else None
        if mention:
            value = mention_value(mention)
            value = value if isinstance(value, dict) else {}
            target = str(value.get('id') or value.get('url') or value.get('start') or mention.get('type'))
        if target is not None:
            out.append([words, target])
    return out


def validate_request(req):
    if req.status not in {'未着手', '対応中', '完了'}:
        raise StatusMissing('状態が書かれていません')
    if not ID_RE.fullmatch(req.id):
        raise RequestIncomplete('依頼IDの形式が不正です')
    if (not req.requester or not req.recipients or
            any(n not in RECIPIENTS for n in req.recipients) or
            not req.fields.get('やること') or not req.fields.get('期限・実行タイミング')):
        raise RequestIncomplete('依頼の必須項目が不足、または宛先が不正です')


def status_value_span(text):
    """(start, end, value) of the status value on the P3 line, read the way fields_from_text
    reads it (str.strip: every kind of space, a no-break space too).  The intake, the writer
    and replace_status all use this one reading (re-review 💚20261125-20 U4)."""
    m = locate_status_line(text)
    raw = m[2]
    start = m.start(2) + len(raw) - len(raw.lstrip())
    value = raw.strip()
    return start, start + len(value), value


def replace_status(text, status):
    if status not in {'未着手', '対応中', '完了'}:
        raise StatusMissing('不正な状態です')
    start, end, value = status_value_span(text)
    if value not in {'未着手', '対応中', '完了'}:
        raise StatusMissing('元の状態が不正です')
    return text[:start] + status + text[end:]


def _report_field_values(text, name):
    """Read labeled references without resolving ambiguous duplicate fields."""
    for line in text.splitlines():
        pair = re.match(r'^\s*([^：:]+)[：:](.*)$', line)
        if pair and normalize_key(pair[1]) == name:
            yield pair[2].strip()


def report_references(text):
    """Retain exact IDs and ambiguity; never guess a malformed ID's target."""
    values = list(_report_field_values(text, '依頼ID'))
    matches = [re.match('^(' + ID_PATTERN + r')(?=$|\s|[（(])', value) for value in values]
    return {match[1] for match in matches if match}, not matches or any(match is None for match in matches)


def report_candidate_ids(text):
    """Conservative targets of a malformed ID field; never accept them as IDs.

    A typo such as an extra suffix still protects the identifiable candidate.
    Purely unknown labels are quarantined without blocking unrelated requests.
    """
    return {match[0] for value in _report_field_values(text, '依頼ID')
            for match in ID_RE.finditer(value)}


def report_result(value):
    """Accept an exact leading outcome; retain annotations only in source text."""
    match = re.match(r'^(完了|一部完了|できなかった)(?=$|\s|[（(])', value)
    if not match:
        raise RequestIncomplete('完了報告のID・報告者・結果を確認してください')
    return match[1]


def validate_report(fields, expected_reporter=None):
    if not {'依頼ID', '報告した子', '結果'} <= fields.keys():
        raise RequestIncomplete('完了報告の必須項目が不足しています')
    match = re.match('^(' + ID_PATTERN + r')(?=$|\s|[（(])', fields['依頼ID'])
    reporter = fields['報告した子'].lstrip('@＠')
    report_result(fields['結果'])
    if (not match or reporter not in RECIPIENTS or reporter == 'りり' or
            (expected_reporter is not None and reporter != expected_reporter)):
        raise RequestIncomplete('完了報告のID・報告者・結果を確認してください')
    return match[1], reporter


def parse_reports(blocks, expected_reporter=None, *, on_invalid=None):
    """Strict by default; patrol may isolate each malformed source report.

    Only a source-format RequestIncomplete is recoverable here. The callback,
    transport, STOP, deadline and unexpected failures propagate normally.
    """
    out = []
    for block, text in _candidates(blocks, {'code', 'paragraph'}):
        first_line = text.lstrip().split('\n', 1)[0]
        if re.search(r'記入例|コピー用ひな型', first_line):
            continue
        raw_ids = list(_report_field_values(text, '依頼ID'))
        candidate = (text.lstrip().startswith('【完了報告】') or
                     (any(raw_ids) and bool(list(_report_field_values(text, '報告した子')))))
        if not candidate:
            continue
        # Empty ID fields and placeholder IDs identify the copy template.
        # A header with no ID field at all is truncated, not a template.
        if len(raw_ids) == 1 and (not raw_ids[0] or 'YYYYMMDD' in raw_ids[0]):
            continue
        try:
            fields = fields_from_text(text, report=True)
            request_id, reporter = validate_report(fields, expected_reporter)
        except RequestIncomplete as exc:
            if on_invalid is None:
                raise
            on_invalid(block, text, exc)
            continue
        url_values = [value for name in URL_FIELDS for value in _report_field_values(text, name)]
        work_url, url_status, url_reason = supplied_work_url(url_values)
        out.append(Report(id=request_id, reporter=reporter, result=report_result(fields['結果']),
                          summary=fields.get('やったこと', ''), block_id=block['id'], text=text,
                          digest=hashlib.sha256(text.encode('utf-8')).hexdigest(),
                          work_url=work_url, work_url_status=url_status, work_url_reason=url_reason))
    return out
