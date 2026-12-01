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
from pathlib import Path
import tempfile
import unittest

from riri import mini_lane as lane
from riri.mini_plan import PAGE_FIELD_EXTRA_URL, PAGE_FIELD_MANY, PAGE_FIELD_NO_ID, find_case, page_field_problem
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
        for value in ('', 'なし', 'https://app.notion.com/p/405f1dff94dc81b9a4fe-f29ee16ae4c9', None,
                      URL + ' https://example.com'):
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


if __name__ == '__main__':
    unittest.main()
