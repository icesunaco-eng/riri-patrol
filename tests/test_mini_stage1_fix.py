"""段1の直し（2026-11-29）：本物の run 3件のうち2件が「報告だけ」で止まった件。

A 報告だけの理由（欠けた資料・案件・直し方）を依頼文と代筆に書く。
B 案件ページの欄に URL かページIDが2つ以上なら、黙って最後を使わずに止める。
C 案件がちょうど1つに決まれば、台帳（進行中プロジェクト）の行は必須にしない。
  案件ページが台帳の行でなくても、案件の登録ページ（NotionページID）が台帳の行ならそれを写す。
D 案件の AGENTS.md の「作業先:」を、確かめてから読む対象に入れ、作業先の AGENTS.md・README を写す。
  段1は読むだけ。段2の書込みは今までどおり止めたまま（表の5行目・資料不足）。
E 代筆の箇条書きが「・- 」と二重にならない。
"""
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest

from riri import mini_lane as lane
from riri.mini_plan import (MAX_TARGETS, PAGE_FIELD_MANY, PAGE_FIELD_NO_ID, check_targets, find_case,
                            page_field_problem)
from riri.parse import parse_reports, parse_requests
from tests.test_mini_lane import LEDGER_DS, PID, Base, FakeMailbox, FakeNotion, request_text
from tests.test_patrol_flow import block

ALIAS = '417f1dff94dc8174b62cdb6b7c3de202'     # 案件の子ページ（台帳の行ではない）
OTHER = '422f1dff94dc81b697c6d2dd790f11f4'
URL = 'https://app.notion.com/p/' + PID


class PageFieldTests(unittest.TestCase):
    def test_one_url_is_fine(self):
        self.assertIsNone(page_field_problem(URL))
        self.assertIsNone(page_field_problem(URL + '?pvs=4'))
        self.assertIsNone(page_field_problem('https://www.notion.so/Title-' + PID + '?p=' + PID))

    def test_two_urls_or_ids_name_no_page(self):
        # 💙20261129-3 の欄そのままの形（1つ目は ID の途中のハイフンの位置がずれていて読めない）
        real = ('https://app.notion.com/p/405f1dff94dc81b9a4fe-f29ee16ae4c9 （S.S.works案件ページ）／ '
                'https://app.notion.com/p/' + OTHER + ' （funfo連携ページ）')
        self.assertEqual(page_field_problem(real), PAGE_FIELD_MANY)
        self.assertEqual(page_field_problem(URL + ' と ' + URL.replace(PID, OTHER)), PAGE_FIELD_MANY)
        self.assertEqual(page_field_problem(URL + '（元は ' + OTHER + '）'), PAGE_FIELD_MANY)

    def test_no_id(self):
        for value in ('', 'なし', 'https://app.notion.com/p/405f1dff94dc81b9a4fe-f29ee16ae4c9', None):
            self.assertEqual(page_field_problem(value), PAGE_FIELD_NO_ID)


class FindCaseFieldsTests(unittest.TestCase):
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
        self.assertEqual((got['kind'], got['reason']), ('none', PAGE_FIELD_MANY))

    def test_primary_and_targets_of_the_one_case(self):
        d = self.case('A', f'## 正本\n- NotionページID: `{PID}`\n- 受付別名ID: `{ALIAS}`（旧入口）\n\n'
                           '## このフォルダと作業先\n- 作業先: `~/keiba-prototype`（本体。読むだけ）\n'
                           '- 作業先：~/work/two\n- 新しい依頼で作業先・返却先を確かめる。\n')
        got = find_case(self.mini, 'https://app.notion.com/p/' + ALIAS)
        self.assertEqual((got['kind'], got['folder'], got['primary']), ('one', d, PID))
        self.assertEqual(got['declared_targets'], ['~/keiba-prototype', '~/work/two'])

    def test_two_different_primary_ids_give_none(self):
        self.case('A', f'NotionページID: {PID}\nNotionページID: {OTHER}\n')
        self.assertIsNone(find_case(self.mini, URL)['primary'])


class CheckTargetsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(os.path.realpath(self.tmp.name))
        self.home = t / 'home'
        (self.home / 'repo').mkdir(parents=True)
        (self.home / '.ssh' / 'keys').mkdir(parents=True)
        (t / 'outside').mkdir()
        self.outside = t / 'outside'

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, *values):
        return check_targets(list(values), home=str(self.home), deny=[str(self.home / '.ssh')])

    def test_home_relative_and_absolute(self):
        ok, problems = self.check('~/repo', str(self.home / 'repo'))
        self.assertEqual((ok, problems), ([str(self.home / 'repo')], []))     # 同じ場所は1つ

    def test_refused_places(self):
        os.symlink(self.outside, self.home / 'link-out')
        ok, problems = self.check('repo', '~/nothing', str(self.outside), '~/link-out', '~/', '~/.ssh/keys',
                                  str(self.home))
        self.assertEqual(ok, [])
        self.assertEqual([why for _, why in problems],
                         ['絶対パスではない', 'フォルダがない', 'ホームの中のフォルダではない', 'ホームの中のフォルダではない',
                          'ホームの中のフォルダではない', '秘密の場所かりり・Codex の場所に重なる',
                          'ホームの中のフォルダではない'])

    def test_containing_a_secret_place_is_fine_and_the_count_is_limited(self):
        names = ['t%d' % i for i in range(MAX_TARGETS + 1)]
        for n in names:
            (self.home / n).mkdir()
        ok, problems = check_targets(['~/' + n for n in names], home=str(self.home),
                                     deny=[str(self.home / 't0' / 'secret')])
        self.assertEqual(len(ok), MAX_TARGETS)
        self.assertEqual(problems, [('~/' + names[-1], '作業先は%dつまで' % MAX_TARGETS)])


class PagedNotion(FakeNotion):
    """ページごとに親（台帳かどうか）を変えられる偽の Notion。"""
    def __init__(self):
        super().__init__()
        self.parents = {}
        self.page_reads = []
        self.pages[ALIAS] = [block('子ページの本文', 'alias-1')]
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
        self.case_dir = self.home / 'みに' / '案件' / '設計'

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

    # ---- C：台帳の行
    def test_case_without_a_ledger_row_works_read_only(self):
        self.notion.parent = NOT_LEDGER
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['missing_always']), (3, []))
        self.assertNotIn('ledger_row', rec['materials'])
        self.assertIn('台帳（進行中プロジェクト）の行：なし', self.prompt(rec))

    def test_alias_page_takes_the_ledger_row_of_the_registered_page(self):
        (self.case_dir / 'AGENTS.md').write_text(f'- NotionページID: `{PID}`\n- 受付別名ID: `{ALIAS}`\n')
        self.notion.parents[ALIAS] = NOT_LEDGER                       # 依頼の案件ページは子ページ
        r = self.take(page_request(1, 'https://app.notion.com/p/' + ALIAS))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['plan']['row'], 3)
        self.assertEqual(rec['materials']['ledger_row']['source'], '進行中プロジェクトの行 ' + PID)
        self.assertEqual(rec['materials']['case_page']['source'], 'https://app.notion.com/p/' + ALIAS)
        self.assertNotIn('台帳（進行中プロジェクト）の行：なし', self.prompt(rec))

    def test_a_page_that_cannot_be_read_is_still_missing(self):
        from riri.errors import PatrolError

        def broken(page_id):
            raise PatrolError('notion down')
        self.notion.read_page = broken
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertIn('ledger_row', rec['missing_always'])
        self.assertEqual(rec['plan']['row'], 1)
        self.assertIn('Notion を読めなかった', rec['plan']['detail'])

    # ---- A・B：報告だけの理由
    def test_unknown_page_reports_only_with_the_reason_and_the_fix(self):
        self.notion.parents[ALIAS] = NOT_LEDGER
        r = self.take(page_request(1, 'https://app.notion.com/p/' + ALIAS))
        report = self.finish(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['plan']['kind']), (1, '報告だけ'))
        detail = rec['plan']['detail']
        for words in ('欠けた資料＝台帳（進行中プロジェクト）の行', '案件＝決まらない（一致する案件がない）', '直し方＝案件ページの欄を'):
            self.assertIn(words, detail)
        self.assertIn('りりの判定：' + detail, self.prompt(rec))
        blockers = [line for line in report.text.splitlines() if line.startswith('ブロッカー：')][0]
        self.assertTrue(blockers.startswith('ブロッカー：りりの判定：欠けた資料＝'), blockers)

    def test_two_urls_report_only_and_read_no_page(self):
        field = URL + ' （案件ページ）／ https://app.notion.com/p/' + OTHER + ' （連携ページ）'
        r = self.take(page_request(1, field))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['plan']['row'], 1)
        self.assertEqual(rec['missing_always'][:2], ['case_page', 'ledger_row'])
        self.assertIn(PAGE_FIELD_MANY, rec['plan']['detail'])
        self.assertNotIn(OTHER, self.notion.page_reads)               # 黙って最後のページを読まない
        self.assertNotIn('case_page', rec['materials'])

    def test_normal_run_has_no_detail(self):
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertNotIn('detail', rec['plan'])
        self.assertNotIn('りりの判定', self.prompt(rec))

    # ---- D：作業先
    def targets(self, *lines):
        (self.case_dir / 'AGENTS.md').write_text(f'- NotionページID: `{PID}`\n' + ''.join(l + '\n' for l in lines))

    def test_targets_are_read_and_their_instructions_copied(self):
        repo = self.home / 'repo'
        repo.mkdir()
        (repo / 'AGENTS.md').write_text('作業先の決まり')
        (repo / 'README.md').write_text('作業先の説明')
        bare = self.home / 'bare'
        bare.mkdir()
        self.targets('- 作業先: `~/repo`（本体）', '- 作業先：~/bare', '- 作業先: ~/nothing', '- 作業先: ~/.ssh')
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['plan']['row'], 3)
        self.assertEqual(rec['plan']['read'], [str(self.case_dir), str(repo), str(bare)])
        self.assertEqual(rec['plan']['write'], [])
        self.assertEqual(rec['materials']['target1_agents']['source'], str(repo / 'AGENTS.md'))
        self.assertEqual(rec['materials']['target1_readme']['source'], str(repo / 'README.md'))
        self.assertFalse(any(k.startswith('target2_') for k in rec['materials']))
        self.assertEqual(rec['plan']['target_problems'],
                         ['~/nothing（フォルダがない）', '~/.ssh（フォルダがない）'])
        prompt = self.prompt(rec)
        self.assertIn('読む対象：' + str(self.case_dir) + '、' + str(repo) + '、' + str(bare), prompt)
        self.assertIn('は読むだけ。試験やビルドは、作業先を run の work に写して', prompt)
        self.assertIn('使えない作業先（読まない）：~/nothing（フォルダがない）', prompt)
        self.assertIn(str(Path(rec['run_dir']) / 'input' / 'target1_agents.txt'), prompt)

    def test_secret_target_is_refused(self):
        (self.home / '.ssh').mkdir()
        self.targets('- 作業先: ~/.ssh')
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual(rec['plan']['read'], [str(self.case_dir)])
        self.assertEqual(rec['plan']['target_problems'], ['~/.ssh（秘密の場所かりり・Codex の場所に重なる）'])

    def test_changed_target_instructions_stop_the_launch(self):
        repo = self.home / 'repo'
        repo.mkdir()
        (repo / 'AGENTS.md').write_text('一つ目')
        self.targets('- 作業先: ~/repo')
        r = self.take(page_request(1, URL))
        real_page_text = lane._page_text
        calls = {'n': 0}

        def page_text(notion, page_id):
            calls['n'] += 1
            if calls['n'] == 2:                    # 起こす直前の取り直しの間に作業先の指示が変わる
                (repo / 'AGENTS.md').write_text('書き換えた')
            return real_page_text(notion, page_id)
        from unittest.mock import patch
        with patch.object(lane, '_page_text', page_text):
            self.tick(r)
        rec = self.first()
        self.assertNotEqual(rec['state'], 'spawning')
        self.assertEqual(self.spawned, [])

    def test_whole_flow_with_targets_launches_and_reports(self):
        repo = self.home / 'repo'
        repo.mkdir()
        (repo / 'README.md').write_text('説明')
        self.targets('- 作業先: ~/repo')
        r = self.take(page_request(1, URL))
        report = self.finish(r)
        self.assertEqual(report.result, '完了')
        rec = self.first()
        self.assertEqual(rec['state'], 'finished')
        self.assertTrue(rec['launch_mark'])

    def test_stage_2_still_writes_nothing(self):
        repo = self.home / 'repo'
        repo.mkdir()
        self.targets('- 作業先: ~/repo')
        cfg = replace(self.cfg, mini_stage=2, mini_write_roots=(str(self.home),))
        self.cfg = cfg
        self.patrol = type(self.patrol)(cfg, self.notion)
        r = self.take(page_request(1, URL))
        self.tick(r)
        rec = self.first()
        self.assertEqual((rec['plan']['row'], rec['plan']['write'], rec['plan']['reason']), (5, [], '資料不足'))
        self.assertIn(str(repo), rec['plan']['read'])


class ReportOnlyDetailTests(unittest.TestCase):
    ONE = {'kind': 'one', 'folder': '/m/案件/競馬', 'reason': ''}

    def test_each_fix(self):
        none = {'kind': 'none', 'folder': None, 'reason': '一致する案件がない'}
        self.assertEqual(lane.report_only_detail(none, ['ledger_row']),
                         '欠けた資料＝台帳（進行中プロジェクト）の行。案件＝決まらない（一致する案件がない）。'
                         '直し方＝案件ページの欄を、~/みに の案件に登録された案件ページ（「進行中プロジェクト」の行など）の'
                         'URL 1つにして、新しい依頼IDで出し直す')
        self.assertIn('案件＝「競馬」に決まった', lane.report_only_detail(self.ONE, ['use_0']))
        self.assertIn('「使うもの」のページ0', lane.report_only_detail(self.ONE, ['use_0']))
        self.assertIn('直し方＝「使うもの」の Notion ページを読めなかった', lane.report_only_detail(self.ONE, ['use_0']))
        self.assertIn('直し方＝Notion を読めなかった', lane.report_only_detail(self.ONE, ['case_page']))
        self.assertIn('直し方＝りり・みにの写しの元が読めない', lane.report_only_detail(self.ONE, ['rules_agents']))
        self.assertIn('みにのルール（~/.codex/AGENTS.md）', lane.report_only_detail(self.ONE, ['rules_agents']))


class ReportBulletTests(unittest.TestCase):
    def test_list_marks_are_not_doubled(self):
        record = {'run_id': 'mini-x', 'request_id': '💚20990101-1', 'fields': {'案件ページ': URL},
                  'materials': {}, 'exit': {}}
        result = {'label': '完了', 'answer': {'summary': '- 一つ目\n* 二つ目\n1. 三つ目\n・四つ目\n-\n3.14 は円周率',
                                            'artifacts': [], 'next': 'x'}}
        body = lane.report_body(record, result, [])
        done = body.split('やったこと：\n')[1].split('\n証拠：')[0]
        self.assertEqual(done, '・一つ目\n・二つ目\n・三つ目\n・四つ目\n・3.14 は円周率')
        report = parse_reports([block(body, 'rep-1')], expected_reporter='みに')[0]
        self.assertEqual(report.result, '完了')
        self.assertNotIn('りりの判定', body)


if __name__ == '__main__':
    unittest.main()
