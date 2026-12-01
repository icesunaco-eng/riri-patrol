"""段1の直し（2026-11-29）：本物の run 3件のうち2件が「報告だけ」で止まった件。

あいすの見直し（💚20261129-3、2026-11-30）に合わせた形：
A 採用：報告だけの理由（欠けた資料と、ない／読めない／台帳外の区別・案件・直し方）を依頼文と代筆に書く。
  秘密の値やフォルダの場所は書かない。
B 変えて採用：案件ページの欄のページIDを正規化し、同じページの書き方違いは1つと数える。
  違うページIDが2つ以上か、ページIDのない URL が一緒にあれば、どれも使わずに止める。
C 不採用：台帳（進行中プロジェクト）の正式な行と、みにの案件1つへの一致は、両方とも今までどおり必須。
D 変えて採用（設計案のみ）：この PR では作業先を読まない（設計案は別に出す）。
E 採用：代筆の箇条書きの先頭の記号を1つにする。番号付きの手順・入れ子・本文中の記号は壊さない。
"""
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from riri import mini_lane as lane, mini_supervisor
from riri.mini_plan import (PAGE_FIELD_EXTRA_URL, PAGE_FIELD_MANY, PAGE_FIELD_NO_ID, find_case, page_field_id,
                           page_field_problem)
from riri.parse import parse_reports, parse_requests
from tests.test_mini_lane import PID, Base, FakeMailbox, FakeNotion, request_text
from tests.test_patrol_flow import block

OTHER = '422f1dff94dc81b697c6d2dd790f11f4'
URL = 'https://app.notion.com/p/' + PID
HYPHENS = '-'.join((PID[:8], PID[8:12], PID[12:16], PID[16:20], PID[20:]))
SAME_PAGE_OTHER_HOST = 'https://www.notion.so/Title-' + HYPHENS + '?pvs=4'


class PageFieldTests(unittest.TestCase):
    def test_one_url_is_fine(self):
        self.assertIsNone(page_field_problem(URL))
        self.assertIsNone(page_field_problem(URL + '?pvs=4'))
        self.assertIsNone(page_field_problem('https://www.notion.so/Title-' + PID + '?p=' + PID))
        self.assertIsNone(page_field_problem(URL + ' （SS WORKS の案件ページ）'))

    def test_the_same_page_written_twice_is_one_page(self):
        # B（あいす）：同じIDの表記違いは1件
        self.assertIsNone(page_field_problem(URL + ' ／ ' + SAME_PAGE_OTHER_HOST))
        self.assertIsNone(page_field_problem(SAME_PAGE_OTHER_HOST + '／' + URL))
        self.assertIsNone(page_field_problem(URL + ' ' + URL))

    def test_two_different_pages_name_no_page(self):
        self.assertEqual(page_field_problem(URL + ' と ' + URL.replace(PID, OTHER)), PAGE_FIELD_MANY)
        self.assertEqual(page_field_problem(URL + '（元は ' + OTHER + '）'), PAGE_FIELD_MANY)

    def test_a_url_without_a_page_id_beside_the_page_names_no_page(self):
        # 💙20261129-3 の欄そのままの形：1つ目の URL は ID の途中のハイフンの位置がずれていてページIDにならない
        real = ('https://app.notion.com/p/405f1dff94dc81b9a4fe-f29ee16ae4c9 （S.S.works案件ページ）／ '
                'https://app.notion.com/p/' + OTHER + ' （funfo連携ページ）')
        self.assertEqual(page_field_problem(real), PAGE_FIELD_EXTRA_URL)
        self.assertEqual(page_field_problem('https://example.com/a ' + URL), PAGE_FIELD_EXTRA_URL)

    def test_no_id(self):
        for value in ('', 'なし', 'https://app.notion.com/p/405f1dff94dc81b9a4fe-f29ee16ae4c9', None):
            self.assertEqual(page_field_problem(value), PAGE_FIELD_NO_ID)


class FindCaseFieldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mini = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def case(self, name, text):
        d = self.mini / '案件' / name
        d.mkdir(parents=True)
        (d / 'AGENTS.md').write_text(text, encoding='utf-8')
        return d

    def test_two_urls_never_pick_the_last(self):
        self.case('B', f'- NotionページID: `{OTHER}`\n')
        got = find_case(self.mini, 'https://app.notion.com/p/x ／ https://app.notion.com/p/' + OTHER)
        self.assertEqual((got['kind'], got['reason']), ('none', PAGE_FIELD_EXTRA_URL))
        got = find_case(self.mini, URL + ' ／ https://app.notion.com/p/' + OTHER)
        self.assertEqual((got['kind'], got['reason']), ('none', PAGE_FIELD_MANY))

    def test_the_same_page_written_twice_finds_the_case(self):
        d = self.case('A', f'- NotionページID: `{PID}`\n')
        got = find_case(self.mini, URL + ' ／ ' + SAME_PAGE_OTHER_HOST)
        self.assertEqual((got['kind'], got['folder']), ('one', d))


class PagedNotion(FakeNotion):
    """ページごとに親（台帳かどうか）を変えられ、読んだページを覚える偽の Notion。"""
    def __init__(self):
        super().__init__()
        self.parents = {}
        self.page_reads = []
        self.pages[OTHER] = [block('別のページの本文', 'other-1')]

    def read_page(self, page_id):
        self.page_reads.append(page_id)
        page = super().read_page(page_id)
        return {**page, 'parent': self.parents.get(page_id, self.parent)}


NOT_LEDGER = {'type': 'page_id', 'page_id': '413f1dff94dc8120bfa6d9ba516c56bb'}


def page_request(number, page_field):
    text = request_text(number=number).replace('案件ページ：https://app.notion.com/p/' + PID, '案件ページ：' + page_field)
    return parse_requests([block(text, 'request-' + str(number))])[0]


class Stage1FlowTests(Base):
    def setUp(self):
        super().setUp()
        self.notion = PagedNotion()
        self.patrol.notion = self.notion

    def tick(self, *rs, box=None):
        return lane.tick(self.patrol, list(rs), mailbox=box or FakeMailbox(), popen=self.popen)

    def first(self):
        return self.store().all_runs()[0]

    def prompt(self, rec):
        return (Path(rec['run_dir']) / 'prompt.txt').read_text()

    def finish(self, r):
        box = FakeMailbox()
        self.tick(r, box=box)
        run = self.run_supervisor()
        self.tick(r, box=box)
        self.tick(r, box=box)
        self.assertEqual(self.store().read(run)['report_state'], 'received')
        return parse_reports(box.blocks, expected_reporter='みに')[0]

    # ---- C（不採用）：台帳の正式な行は今までどおり必須
    def test_case_without_a_ledger_row_still_reports_only(self):
        self.notion.parent = NOT_LEDGER
        r = self.take(page_request(1, URL))
        report = self.finish(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['plan']['kind']), (1, '報告だけ'))
        self.assertEqual(rec['missing_always'], ['ledger_row'])
        self.assertNotIn('ledger_row', rec['materials'])
        detail = rec['plan']['detail']
        for words in ('欠けた資料＝台帳（進行中プロジェクト）の行（台帳外）', '案件＝「設計」に決まった',
                      '直し方＝案件ページの欄を、進行中プロジェクトの正式な行で'):
            self.assertIn(words, detail)
        self.assertIn('りりの判定：' + detail, self.prompt(rec))
        blockers = [line for line in report.text.splitlines() if line.startswith('ブロッカー：')][0]
        self.assertTrue(blockers.startswith('ブロッカー：りりの判定：欠けた資料＝台帳'), blockers)

    def test_a_page_that_cannot_be_read_is_missing_as_unreadable(self):
        from riri.errors import PatrolError

        def broken(page_id):
            raise PatrolError('notion down')
        self.notion.read_page = broken
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertIn('ledger_row', rec['missing_always'])
        self.assertEqual(rec['plan']['row'], 1)
        self.assertIn('台帳（進行中プロジェクト）の行（読めない）', rec['plan']['detail'])
        self.assertIn('直し方＝Notion を読めなかった', rec['plan']['detail'])

    # ---- A・B：報告だけの理由
    def test_unknown_page_says_no_case_was_found(self):
        self.notion.pages[OTHER] = [block('別のページの本文', 'other-1')]
        r = self.take(page_request(1, 'https://app.notion.com/p/' + OTHER))
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['plan']['kind']), (2, '報告だけ'))
        self.assertIn('案件＝決まらない（一致する案件がない）', rec['plan']['detail'])
        self.assertIn('直し方＝案件ページの欄を、進行中プロジェクトの正式な行で、みにの案件フォルダに登録された',
                      rec['plan']['detail'])

    def test_two_pages_report_only_and_read_no_page(self):
        field = URL + ' （案件ページ）／ https://app.notion.com/p/' + OTHER + ' （連携ページ）'
        r = self.take(page_request(1, field))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['plan']['row'], 1)
        self.assertEqual(rec['missing_always'][:2], ['case_page', 'ledger_row'])
        detail = rec['plan']['detail']
        self.assertIn('欠けた資料＝案件ページ（ない）、台帳（進行中プロジェクト）の行（ない）', detail)
        self.assertIn(PAGE_FIELD_MANY, detail)
        self.assertIn('ほかのページは「使うもの」に書いて', detail)
        self.assertEqual(self.notion.page_reads, [])                  # 黙って最後のページを読まない
        self.assertNotIn('case_page', rec['materials'])

    def test_the_same_page_written_twice_works(self):
        r = self.take(page_request(1, URL + ' ／ ' + SAME_PAGE_OTHER_HOST))
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['plan']['kind'], rec['missing_always']), (3, '通常（読むだけ）', []))
        self.assertNotIn('detail', rec['plan'])
        self.assertNotIn('りりの判定', self.prompt(rec))

    def test_missing_local_material_names_no_path(self):
        (self.home / '.codex' / 'AGENTS.md').unlink()
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        detail = rec['plan']['detail']
        self.assertIn('欠けた資料＝みにのルール（ない）', detail)
        self.assertIn('直し方＝りり・みにの写しの元が読めない', detail)
        for path in ('~/', '.codex', str(self.home)):
            self.assertNotIn(path, detail)

    def test_stage_2_row_5_has_no_detail(self):
        cfg = replace(self.cfg, mini_stage=2, mini_write_roots=(str(self.home),))
        self.cfg = cfg
        self.patrol = type(self.patrol)(cfg, self.notion)
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['plan']['reason']), (5, '資料不足'))
        self.assertNotIn('detail', rec['plan'])


class ReportOnlyDetailTests(unittest.TestCase):
    ONE = {'kind': 'one', 'folder': '/m/案件/競馬', 'reason': ''}

    def test_each_fix(self):
        none = {'kind': 'none', 'folder': None, 'reason': '一致する案件がない'}
        self.assertEqual(
            lane.report_only_detail(none, ['ledger_row'], {'ledger_row': '台帳外'}),
            '欠けた資料＝台帳（進行中プロジェクト）の行（台帳外）。案件＝決まらない（一致する案件がない）。'
            '直し方＝案件ページの欄を、進行中プロジェクトの正式な行で、みにの案件フォルダに登録されたページの URL 1つにして、'
            '新しい依頼IDで出し直す（台帳の行かみにの登録がない案件なら、足すかどうかはたかむねが決める）')
        many = {'kind': 'many', 'folder': None, 'reason': '一致する案件が2つ以上ある'}
        self.assertIn('みにかたかむねに返す', lane.report_only_detail(many, []))
        extra = {'kind': 'none', 'folder': None, 'reason': PAGE_FIELD_EXTRA_URL}
        self.assertIn('依頼を分ける', lane.report_only_detail(extra, ['case_page', 'ledger_row']))
        use = lane.report_only_detail(self.ONE, ['use_0'], {'use_0': 'リンク先がない'})
        self.assertIn('案件＝「競馬」に決まった', use)
        self.assertIn('「使うもの」の1つ目のページ（リンク先がない）', use)
        self.assertIn('直し方＝「使うもの」の Notion ページを読めなかった', use)
        self.assertIn('直し方＝Notion を読めなかった',
                      lane.report_only_detail(self.ONE, ['case_page'], {'case_page': '読めない'}))
        self.assertIn('直し方＝案件ページの欄を、進行中プロジェクトの正式な行で',
                      lane.report_only_detail(self.ONE, ['ledger_row'], {'ledger_row': '台帳外'}))
        self.assertIn('直し方＝りり・みにの写しの元が読めない',
                      lane.report_only_detail(self.ONE, ['rules_agents'], {'rules_agents': '読めない'}))


class ReportBulletTests(unittest.TestCase):
    def body(self, summary):
        record = {'run_id': 'mini-x', 'request_id': '💚20990101-1', 'fields': {'案件ページ': URL},
                  'materials': {}, 'exit': {}}
        result = {'label': '完了', 'answer': {'summary': summary, 'artifacts': [], 'next': 'x'}}
        return lane.report_body(record, result, [])

    def done(self, body):
        return body.split('やったこと：\n')[1].split('\n証拠：')[0]

    def test_one_mark_per_line(self):
        body = self.body('- 一つ目\n* 二つ目\n・三つ目\n• 四つ目\n-\nふつうの行\n3.14 は円周率')
        self.assertEqual(self.done(body), '・一つ目\n・二つ目\n・三つ目\n・四つ目\n・ふつうの行\n・3.14 は円周率')
        report = parse_reports([block(body, 'rep-1')], expected_reporter='みに')[0]
        self.assertEqual(report.result, '完了')
        self.assertNotIn('りりの判定', body)

    def test_numbered_steps_nesting_and_inner_marks_are_kept(self):
        body = self.body('1. 手順の一つ目\n2) 二つ目\n  - 入れ子の項目\n    * さらに入れ子\n'
                         '- 本文中の - と * と ・ はそのまま\n-1 度は数字')
        self.assertEqual(self.done(body), '1. 手順の一つ目\n2) 二つ目\n  ・入れ子の項目\n    ・さらに入れ子\n'
                                          '・本文中の - と * と ・ はそのまま\n・-1 度は数字')
        report = parse_reports([block(body, 'rep-2')], expected_reporter='みに')[0]
        self.assertIn('2) 二つ目', report.summary)
        self.assertIn('    ・さらに入れ子', report.text)


# ---------------------------------------------------------------- みにの独立検証（💚20261201-1）の指摘

class ReviewPageFieldTests(unittest.TestCase):
    """指摘1：案件ページの欄は URL ごとに分けて、パスの末尾のページIDで決める。並び順で理由が変わらない。"""

    def test_a_block_anchor_of_the_page_is_the_same_page(self):
        for value in (URL + '#' + OTHER, URL + '?pvs=4#' + OTHER, SAME_PAGE_OTHER_HOST + '#' + OTHER,
                      URL + '#' + OTHER + ' （SS WORKS の案件ページ）', URL + '#' + OTHER + '　／ ' + URL):
            self.assertEqual(page_field_id(value), (PID, None), value)
            self.assertIsNone(page_field_problem(value), value)

    def test_the_page_in_the_query_does_not_count_as_a_second_url(self):
        # 💚20261201-8: 入口(B)の案件IDはパスの末尾だけで決まる。
        self.assertEqual(page_field_id('https://www.notion.so/Title-' + PID + '?p=' + OTHER + '&pm=s'),
                         (PID, None))
        self.assertEqual(page_field_id('https://www.notion.so/Title-' + PID + '?p=' + HYPHENS.upper()), (PID, None))

    def test_an_extra_url_is_named_in_any_order(self):
        extra = 'https://example.com/a'
        for value in (URL + ' ' + extra, extra + ' ' + URL, URL + '　' + extra, extra + '　' + URL,
                      URL + '、' + extra, extra + '，' + URL, URL + '（' + extra + '）', extra + '／' + URL,
                      URL + ' https://example.com'):
            self.assertEqual(page_field_id(value), (None, PAGE_FIELD_EXTRA_URL), value)

    def test_a_longer_hex_run_is_no_page_id(self):
        for value in ('https://app.notion.com/p/' + PID + 'a', 'https://app.notion.com/p/a' + PID, PID + '0', 'f' + PID):
            self.assertEqual(page_field_id(value), (None, PAGE_FIELD_NO_ID), value)

    def test_an_id_written_outside_the_url_still_stops(self):
        self.assertEqual(page_field_id(URL + '（元は ' + OTHER + '）'), (None, PAGE_FIELD_MANY))
        self.assertEqual(page_field_id(URL + ' ' + HYPHENS), (PID, None))
        self.assertEqual(page_field_id(PID), (PID, None))

    def test_find_case_uses_the_same_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / '案件' / 'A'
            d.mkdir(parents=True)
            (d / 'AGENTS.md').write_text(f'- NotionページID: `{PID}`\n', encoding='utf-8')
            got = find_case(Path(tmp), URL + '#' + OTHER)
            self.assertEqual((got['kind'], got['folder']), ('one', d))
            got = find_case(Path(tmp), 'https://example.com/a ' + URL)
            self.assertEqual((got['kind'], got['reason']), ('none', PAGE_FIELD_EXTRA_URL))


class FlakyLedgerNotion(PagedNotion):
    """台帳の照会（read_page）が、決まった回から読めなくなる偽の Notion。最初は台帳外を返す。"""

    def __init__(self, broken_from):
        super().__init__()
        self.parent = NOT_LEDGER
        self.ledger_calls = 0
        self.broken_from = broken_from

    def read_page(self, page_id):
        from riri.errors import PatrolError
        self.ledger_calls += 1
        if self.ledger_calls >= self.broken_from:
            raise PatrolError('notion down')
        return super().read_page(page_id)


class ReviewFlowTests(Stage1FlowTests):
    def test_an_unreadable_candidate_requires_a_person_even_with_a_ledger_row(self):
        inaccessible = self.home / 'みに' / '案件' / '別候補'
        inaccessible.mkdir()
        agents = inaccessible / 'AGENTS.md'
        agents.write_text(f'NotionページID: {OTHER}\n')
        r = self.take(page_request(1, URL))

        def deny_agents(operation):
            def with_permissions(path, *args, **kwargs):
                if Path(path) == agents:
                    raise PermissionError(str(path))
                return operation(path, *args, **kwargs)
            return with_permissions

        with patch('os.lstat', deny_agents(os.lstat)), patch('os.open', deny_agents(os.open)):
            self.tick(r)
        rec = self.first()
        self.assertIn('ledger_row', rec['materials'])
        self.assertEqual((rec['case']['kind'], rec['plan']['row'], rec['plan']['read']), ('unreadable', 2, []))
        self.assertIn('読めない', rec['plan']['detail'])
        self.assertIn('みにかたかむねに返す', rec['plan']['detail'])
        self.assertIn('りりの判定：' + rec['plan']['detail'], self.prompt(rec))

    def test_use_material_raw_url_followed_by_prose_punctuation(self):
        req = request_text() + '使うもの：参照（https://app.notion.com/p/' + OTHER + '）。\n'
        r = self.take(parse_requests([block(req, 'request-1')])[0])
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['missing_always']), (3, []))
        self.assertIn('use_0', rec['materials'])

    """指摘1（流れ）・指摘2（X4 で欠けた理由だけが変わる）・提案1・提案2。"""

    def launch_and_report(self, r):
        box = FakeMailbox()
        run = self.run_supervisor()
        self.tick(r, box=box)
        self.tick(r, box=box)
        self.assertEqual(self.store().read(run)['report_state'], 'received')
        return parse_reports(box.blocks, expected_reporter='みに')[0]

    def blockers(self, report):
        return [line for line in report.text.splitlines() if line.startswith('ブロッカー：')][0]

    def test_a_block_anchor_in_the_field_runs_normally(self):
        r = self.take(page_request(1, URL + '#' + OTHER))
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['missing_always']), (3, []))
        self.assertEqual(set(self.notion.page_reads), {PID})

    def test_alternate_spellings_with_tabs_keep_the_source_reference_canonical(self):
        # 💚20261201-8: the original field is kept in the request snapshot, not the prompt's path list.
        field = URL + '\t／' + SAME_PAGE_OTHER_HOST
        r = self.take(page_request(1, field))
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['state'], rec['plan']['row']), ('spawning', 3))
        self.assertEqual(rec['fields']['案件ページ'], field)
        self.assertIn('case_page（元：' + URL + '）', self.prompt(rec))
        request_copy = Path(rec['run_dir']) / 'input' / 'request.txt'
        self.assertIn(field, request_copy.read_text())

    def test_x4_a_reason_changed_before_the_patrol_check_is_prepared_again(self):
        self.notion = FlakyLedgerNotion(broken_from=2)       # 1回目は台帳外、巡回の確認から読めない
        self.patrol.notion = self.notion
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual(self.spawned, [])                    # 古い判定文のまま起こさない
        self.assertNotIn('launch_mark', rec)
        self.assertEqual(rec['x4_mismatch'], 1)
        self.tick(r)                                          # 次の巡回で作り直す
        rec = self.first()
        self.assertEqual(rec['state'], 'spawning')
        self.assertIn('台帳（進行中プロジェクト）の行（読めない）', rec['plan']['detail'])
        self.assertNotIn('台帳外', self.prompt(rec))
        report = self.launch_and_report(r)
        self.assertIn('（読めない）', self.blockers(report))
        self.assertNotIn('台帳外', self.blockers(report))

    def test_x4_a_reason_changed_before_the_supervisor_check_is_not_launched(self):
        self.notion = FlakyLedgerNotion(broken_from=3)       # 巡回の2回は台帳外、見張り役の確認から読めない
        self.patrol.notion = self.notion
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['state'], 'spawning')
        self.assertIn('（台帳外）', rec['plan']['detail'])
        run = rec['run_id']
        self.assertEqual(lane.run_supervisor(self.cfg, run, notion=self.notion), 1)
        rec = self.store().read(run)
        self.assertNotIn('launch_mark', rec)
        self.assertEqual(rec['not_started']['reason'], 'request recheck: materials')
        self.assertEqual(rec['x4_mismatch'], 1)
        self.tick(r)                                          # 作り直す。判定文は「読めない」でそろう
        rec = self.store().read(run)
        self.assertEqual(rec['state'], 'spawning')
        self.assertIn('台帳（進行中プロジェクト）の行（読めない）', rec['plan']['detail'])
        self.assertNotIn('台帳外', self.prompt(rec))
        report = self.launch_and_report(r)
        self.assertIn('（読めない）', self.blockers(report))
        self.assertNotIn('台帳外', self.blockers(report))

    def test_the_same_reason_twice_still_launches(self):
        self.notion = FlakyLedgerNotion(broken_from=1)       # ずっと読めない：変わっていないので起こす
        self.patrol.notion = self.notion
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['state'], rec.get('x4_mismatch', 0)), ('spawning', 0))
        report = self.launch_and_report(r)
        self.assertIn('りりの判定：欠けた資料＝台帳（進行中プロジェクト）の行（読めない）', self.blockers(report))

    def test_x4_a_case_folder_moved_before_the_supervisor_check_is_not_launched(self):
        # 同じ種類（のあが見つけた）：AGENTS.md と案件メモの中身が同じまま案件フォルダが移ると、
        # 資料のハッシュは同じでも、起動文の「読む対象」が古い場所のままになる
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['plan']['row'], 3)
        old = self.home / 'みに' / '案件' / '設計'
        old.rename(old.with_name('設計2'))
        self.assertEqual(lane.run_supervisor(self.cfg, rec['run_id'], notion=self.notion), 1)
        rec = self.store().read(rec['run_id'])
        self.assertNotIn('launch_mark', rec)
        self.assertEqual(rec['x4_changed'], ['りりの判定'])
        self.tick(r)
        rec = self.store().read(rec['run_id'])
        self.assertEqual(rec['plan']['read'], [str(old.with_name('設計2'))])
        self.assertIn('読む対象：' + str(old.with_name('設計2')), self.prompt(rec))

    def test_x4_a_case_folder_moved_during_the_last_snapshot_is_not_launched(self):
        # 💚20261201-8: the last lookup sees a move after the materials were re-read.
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        old = self.home / 'みに' / '案件' / '設計'
        new = old.with_name('設計2')
        snapshots = iter((False, True))
        snapshot = lane.launch_snapshot

        def move_at_the_last_snapshot(cfg):
            if next(snapshots):
                old.rename(new)
            return snapshot(cfg)

        with patch.object(lane, 'launch_snapshot', side_effect=move_at_the_last_snapshot), \
                patch.object(mini_supervisor, 'supervise') as launch:
            self.assertEqual(lane.run_supervisor(self.cfg, rec['run_id'], notion=self.notion), 1)
        launch.assert_not_called()
        rec = self.store().read(rec['run_id'])
        self.assertNotIn('launch_mark', rec)
        self.assertEqual(rec['x4_changed'], ['りりの判定'])
        self.tick(r)
        rec = self.store().read(rec['run_id'])
        self.assertEqual(rec['plan']['read'], [str(new)])
        self.assertIn('読む対象：' + str(new), self.prompt(rec))

    def test_many_unreadable_pages_keep_the_case_and_the_fix_in_the_report(self):
        # 指摘3 の再現どおり：「使うもの」の30ページが読めない
        from riri.errors import PatrolError
        notion = self.notion
        known = set(notion.pages)
        real = notion.read_blocks

        def read_blocks(page_id):
            if page_id not in known and page_id != self.cfg.requests_page:
                raise PatrolError('notion down')
            return real(page_id)
        notion.read_blocks = read_blocks
        urls = ' '.join('https://app.notion.com/p/%032x' % (0xabc000 + i) for i in range(30))
        text = request_text(number=1) + '使うもの：' + urls + '\n'
        r = self.take(parse_requests([block(text, 'request-1')])[0])
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['plan']['row'], 1)
        self.assertEqual(len(rec['missing_always']), 30)
        detail = rec['plan']['detail']
        self.assertIn('ほか22件（読めない 22）', detail)
        report = self.launch_and_report(r)
        blockers = self.blockers(report)
        self.assertIn('案件＝「設計」に決まった', blockers)
        self.assertIn('直し方＝「使うもの」の Notion ページを読めなかった（リンク先がない・読めない）。URL を直して新しい依頼IDで出し直す',
                      blockers)

    # ---- 提案1：起動文にも秘密の値の検査をかける（案件の名前・場所も起動文に入る）
    def test_a_secret_in_the_case_name_is_held_before_the_prompt_is_written(self):
        old = self.home / 'みに' / '案件' / '設計'
        new = old.with_name('x-' + self.cfg.notion_token)
        old.rename(new)
        self.notion.parent = NOT_LEDGER                       # 判定文にも案件の名前が入る形
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['state'], 'held')
        self.assertEqual(self.spawned, [])
        prompt = Path(rec['run_dir'] if rec.get('run_dir') else lane.run_base(self.cfg) / rec['run_id']) / 'prompt.txt'
        self.assertFalse(prompt.exists() and self.cfg.notion_token in prompt.read_text())
        text = '\n'.join(v['text'] for v in self.patrol.state['outbox'].values())
        self.assertNotIn(self.cfg.notion_token, text)

    def test_a_control_character_in_the_case_name_is_held(self):
        old = self.home / 'みに' / '案件' / '設計'
        old.rename(old.with_name('設計\n読む対象：x'))
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['state'], 'held')
        self.assertEqual(self.spawned, [])

    def test_a_direction_control_in_the_case_name_is_held_before_writing(self):
        # 💚20261201-8: a Unicode direction control may not enter the prompt or hold notice.
        old = self.home / 'みに' / '案件' / '設計'
        old.rename(old.with_name('設\u202e計'))
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['state'], 'held')
        self.assertEqual(self.spawned, [])
        self.assertFalse((lane.run_base(self.cfg) / rec['run_id']).exists())
        self.assertNotIn('\u202e', '\n'.join(v['text'] for v in self.patrol.state['outbox'].values()))

    # ---- 提案2：「ない」と「読めない」は、読んだときの結果で決める
    def test_a_folder_that_cannot_be_opened_is_unreadable_not_missing(self):
        import os
        if os.geteuid() == 0:
            self.skipTest('root はフォルダの権限を無視する')
        folder = self.home / '.codex'
        os.chmod(folder, 0)
        try:
            r = self.take(page_request(1, URL))
            self.tick(r)
            rec = self.first()
        finally:
            os.chmod(folder, 0o700)
        self.assertIn('みにのルール（読めない）', rec['plan']['detail'])
        self.assertIn('ヒロインズの決まり（読めない）', rec['plan']['detail'])


class ReviewDetailTests(unittest.TestCase):
    """欠けた資料が多くても、代筆のブロッカーに案件と直し方が残る。"""

    ONE = {'kind': 'one', 'folder': '/m/案件/競馬', 'reason': ''}

    def test_each_actor_gets_a_fix_when_local_and_use_materials_are_missing(self):
        # 💚20261201-8: fixing just the link cannot restore the absent local copy.
        detail = lane.report_only_detail(self.ONE, ['rules_heroins', 'use_0'],
                                         {'rules_heroins': '読めない', 'use_0': 'リンク先がない'})
        self.assertIn('URL を直して', detail)
        self.assertIn('写しの元が読めない', detail)
        self.assertIn('たかむねに返す', detail)
        self.assertLessEqual(len(detail), 600)

    def report(self, detail):
        record = {'run_id': 'mini-x', 'request_id': '💚20990101-1', 'fields': {'案件ページ': URL},
                  'materials': {}, 'exit': {}, 'plan': {'row': 1, 'kind': '報告だけ', 'detail': detail}}
        result = {'label': 'できなかった', 'reason': '', 'answer': {'summary': 'x', 'artifacts': [], 'next': 'x'},
                  'thread_id': 'th-1'}
        body = lane.report_body(record, result, [])
        return [line for line in body.splitlines() if line.startswith('ブロッカー：')][0]

    def test_many_missing_pages_keep_the_case_and_the_fix(self):
        names = ['use_%d' % i for i in range(30)]
        why = {n: ('リンク先がない' if i % 10 == 0 else '読めない') for i, n in enumerate(names)}
        detail = lane.report_only_detail(self.ONE, names, why)
        self.assertLessEqual(len(detail), 600)
        self.assertIn('「使うもの」の1つ目のページ（リンク先がない）', detail)
        self.assertIn('ほか22件（読めない 20・リンク先がない 2）', detail)
        self.assertIn('案件＝「競馬」に決まった', detail)
        self.assertTrue(detail.endswith('URL を直して新しい依頼IDで出し直す'), detail)
        blockers = self.report(detail)
        self.assertIn('りりの判定：' + detail, blockers)
        self.assertNotIn('…', blockers)

    def test_the_longest_detail_fits(self):
        names = ['ledger_row', 'case_page', 'rules_agents', 'rules_heroins', 'mini_agents', 'case_agents', 'case_memo'] \
            + ['use_%d' % i for i in range(120)]
        why = {n: 'リンク先がない' for n in names}
        for case in ({'kind': 'one', 'folder': '/m/案件/' + '長' * 300, 'reason': ''},
                     {'kind': 'none', 'folder': None, 'reason': PAGE_FIELD_EXTRA_URL},
                     {'kind': 'many', 'folder': None, 'reason': '一致する案件が2つ以上ある'}):
            detail = lane.report_only_detail(case, names, why)
            self.assertLessEqual(len(detail), 600, detail)
            self.assertIn('直し方＝', detail)
            self.assertIn('りりの判定：' + detail, self.report(detail))

    def test_the_case_name_is_one_short_line(self):
        detail = lane.report_only_detail({'kind': 'one', 'folder': '/m/案件/a\nb\x07c d', 'reason': ''},
                                         ['ledger_row'], {'ledger_row': '台帳外'})
        self.assertIn('案件＝「a b c d」に決まった', detail)
        long = lane.report_only_detail({'kind': 'one', 'folder': '/m/案件/' + 'あ' * 100, 'reason': ''},
                                       ['ledger_row'], {'ledger_row': '台帳外'})
        self.assertIn('案件＝「' + 'あ' * 40 + '…」に決まった', long)


class ReviewBulletTests(ReportBulletTests):
    """指摘4：先頭の行の字下げを残し、重なった先頭の印は1つにする。"""

    def test_first_line_indent_and_doubled_marks(self):
        body = self.body('\n  - 先頭の入れ子\n・ - 二重の印\n- ・ 逆の二重\n* - • 三重\n1. 手順\n'
                         '- 1. 印のあとの番号\n- 本文中の - はそのまま\n- -1 度は数字\n  \n')
        self.assertEqual(self.done(body), '  ・先頭の入れ子\n・二重の印\n・逆の二重\n・三重\n1. 手順\n'
                                          '・1. 印のあとの番号\n・本文中の - はそのまま\n・-1 度は数字')
        report = parse_reports([block(body, 'rep-3')], expected_reporter='みに')[0]
        self.assertEqual(report.result, '完了')
        self.assertIn('  ・先頭の入れ子', report.text)

    def test_a_long_summary_is_cut_once(self):
        body = self.body('  - ' + 'あ' * 2000)
        done = self.done(body)
        self.assertTrue(done.startswith('  ・あ'))
        self.assertTrue(done.endswith('…'))

    def test_japanese_numbered_steps_are_kept(self):
        body = self.body('１．確認：合格\n  ２）照合\n1.3 章を読む')
        self.assertEqual(self.done(body), '１．確認：合格\n  ２）照合\n・1.3 章を読む')
        report = parse_reports([block(body, 'rep-number')], expected_reporter='みに')[0]
        self.assertEqual(report.summary, self.done(body))

if __name__ == '__main__':
    unittest.main()
