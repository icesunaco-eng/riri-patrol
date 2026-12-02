"""依頼文に書いた場所を、段1の読む対象に入れる（2026-12-02 たかむね決定）。

💚20261202-4・-5 で、依頼文の「手順」に書いた のあ のクローンと記録のフォルダーを、みにが
「この run の閲覧範囲外」として読まずに止まった。起動文の「読む対象」が案件フォルダーだけだったため。
決めたこと：依頼文の「手順」「使うもの」に書いた絶対パスを、読む対象に足す（ホームの下に実在するもの
だけ。隠しフォルダー・~/Library・~/ヒロインズ㊙️・.env・りりの state と .env・run の置き場は除く）。
読むだけで、書ける場所には入れない。サンドボックスは変えない（「今は変えない」）。
"""
import os
from pathlib import Path
import tempfile
import unittest

from riri import mini_lane as lane
from riri.mini_plan import REQUEST_READ_LIMIT, request_read_targets, workplace
from riri.parse import parse_requests
from tests.test_mini_lane import PID, Base, FakeMailbox, request_text
from tests.test_patrol_flow import block


class TargetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(os.path.realpath(self.tmp.name)) / 'home'
        for rel in ('のあ/案件/自社アプリ開発/app/apps/customer', 'のあ/案件/自社アプリ開発/直し-20261202',
                    'みに/案件/WAIKIKI COFFEE', 'keiba-prototype', '.ssh', '.codex', '.codex-riri', '.config/21st',
                    'Library/Keychains', 'ヒロインズ㊙️/x', 'riri-patrol/state/mini', 'riri-patrol/riri', 'runs/r1',
                    'のあ/案件/競馬'):
            (self.home / rel).mkdir(parents=True)
        for rel in ('のあ/.env', 'のあ/案件/自社アプリ開発/app/apps/customer/.env',
                    'のあ/案件/自社アプリ開発/app/apps/customer/.env.example', 'riri-patrol/.env',
                    'のあ/案件/自社アプリ開発/直し-20261202/作業記録.md', '.codex-riri/auth.json'):
            (self.home / rel).write_text('x')
        (self.home / 'のあ/案件/競馬/keiba-prototype').symlink_to(self.home / 'keiba-prototype')
        (self.home / 'のあ/案件/鍵').symlink_to(self.home / '.ssh')
        (self.home / '.link-to-app').symlink_to(self.home / 'のあ/案件/自社アプリ開発/app')
        self.excluded = [str(self.home / 'riri-patrol/state'), str(self.home / 'riri-patrol/.env'),
                         str(self.home / 'runs'), str(self.home / '.codex-riri')]

    def tearDown(self):
        self.tmp.cleanup()

    def targets(self, steps='', uses=''):
        return request_read_targets({'手順': steps, '使うもの': uses}, home=str(self.home), excluded=self.excluded)

    def h(self, rel):
        return str(self.home / rel)

    def test_the_two_folders_of_20261202_5(self):
        # 本物の 💚20261202-5 の書き方（全角のかっこ・句点が続く、末尾の「/」つき）
        steps = (f'1. 対象のコード：のあの手元のクローン {self.h("のあ/案件/自社アプリ開発/app")}（main 1b059cf、変更なし）。'
                 'ここは読むだけにして、run の中に git clone してから試す。\n'
                 f'2. 前回の報告：{self.h("のあ/案件/自社アプリ開発/直し-20261202")}/（作業記録.md・写し）。')
        got, skipped = self.targets(steps, '上の2つのフォルダ（読むだけ）。.env は読まない。')
        self.assertEqual(got, [self.h('のあ/案件/自社アプリ開発/app'), self.h('のあ/案件/自社アプリ開発/直し-20261202')])
        self.assertEqual(skipped, [])

    def test_order_tilde_files_duplicates_and_links(self):
        steps = (f'~/のあ/案件/自社アプリ開発/直し-20261202/作業記録.md を読む。{self.h("のあ/案件/競馬/keiba-prototype")} と '
                 f'{self.h("keiba-prototype")} は同じ。')
        got, skipped = self.targets(steps, f'クローン{self.h("みに/案件/WAIKIKI COFFEE")}。')
        self.assertEqual(got, [self.h('のあ/案件/自社アプリ開発/直し-20261202/作業記録.md'), self.h('keiba-prototype'),
                               self.h('みに/案件/WAIKIKI COFFEE')])          # リンクは実パスで、重なりは1つ
        self.assertEqual(skipped, [])

    def test_spaces_only_when_the_longer_place_exists(self):
        got, _ = self.targets(f'{self.h("みに/案件/WAIKIKI COFFEE")} と ~/keiba-prototype と ~/のあ/案件/競馬')
        self.assertEqual(got, [self.h('みに/案件/WAIKIKI COFFEE'), self.h('keiba-prototype'), self.h('のあ/案件/競馬')])

    def test_secret_hidden_and_outside_places_are_left_out(self):
        cases = {
            '~/.ssh': '隠しフォルダー', '~/.ssh/id_rsa': '隠しフォルダー', '~/.codex/AGENTS.md': '隠しフォルダー',
            '~/.config/21st': '隠しフォルダー', '~/.link-to-app': '隠しフォルダー',
            self.h('.codex-riri/auth.json'): '隠しフォルダー',
            '~/Library/Keychains': '秘密の場所', '~/ヒロインズ㊙️/x': '秘密の場所',
            '~/のあ/.env': '秘密の場所', '~/のあ/案件/自社アプリ開発/app/apps/customer/.env': '秘密の場所',
            '~/のあ/案件/自社アプリ開発/app/apps/customer/.env.example': '秘密の場所',
            '~/riri-patrol/.env': '秘密の場所', '~/riri-patrol/state/mini': '秘密の場所',
            '~/runs/r1': '秘密の場所', '~/のあ/案件/鍵': '隠しフォルダー',
            str(self.home): 'ホームそのもの', '/etc/hosts': 'ホームの外', '~/のあ/ないフォルダ': 'ない',
        }
        for place, why in cases.items():
            with self.subTest(place=place):
                got, skipped = self.targets(f'1. {place} を読む。')
                self.assertEqual(got, [])
                self.assertEqual(skipped, [place + '（' + why + '）'])

    def test_words_that_are_not_places_are_ignored_quietly(self):
        got, skipped = self.targets('https://github.com/icesunaco-eng/app/pull/33 と apps/customer と main/fix と 1/2 と '
                                    'supabase/migrations・db-tests と /tmp-ではない')
        self.assertEqual((got, skipped), ([], []))

    def test_other_fields_are_not_read(self):
        fields = {'やってはいけないこと': f'{self.h("keiba-prototype")} への書き込み', 'やること': f'{self.h("のあ/案件/競馬")}',
                  '手順': '1. 読む'}
        self.assertEqual(request_read_targets(fields, home=str(self.home), excluded=self.excluded), ([], []))

    def test_unprintable_characters_are_never_shown(self):
        for bad in ('\x07', '‮', '‏', '﻿'):
            with self.subTest(bad=repr(bad)):
                got, skipped = self.targets(f'{self.h("keiba-prototype")}{bad}x と')
                self.assertEqual(got, [])
                self.assertEqual(skipped, ['（使えない文字を含む場所）'])
        # 改行の仲間（  など）は、場所の終わりとして扱う（その前までが場所）
        for sep in (' ', '\x1c', '\x85'):
            with self.subTest(sep=repr(sep)):
                self.assertEqual(self.targets(f'{self.h("keiba-prototype")}{sep}x'), ([self.h('keiba-prototype')], []))

    def test_limit(self):
        for n in range(REQUEST_READ_LIMIT + 2):
            (self.home / 'のあ' / ('d' + str(n))).mkdir()
        steps = ' と '.join('~/のあ/d' + str(n) for n in range(REQUEST_READ_LIMIT + 2))
        got, skipped = self.targets(steps)
        self.assertEqual(len(got), REQUEST_READ_LIMIT)
        self.assertEqual(len(skipped), 2)
        self.assertIn('か所を超えた', skipped[0])


class TableTests(unittest.TestCase):
    def plan(self, stage, **kw):
        base = dict(always_ok=True, case={'kind': 'one', 'folder': '/h/みに/案件/設計'}, stage=stage, write_ok=True,
                    case_folder_real='/h/みに/案件/設計', write_roots=['/h'], targets=[],
                    request_reads=['/h/のあ/案件/a', '/h/みに/案件/設計'])
        base.update(kw)
        return workplace(**base)

    def test_read_only_at_every_stage(self):
        self.assertEqual(self.plan(1)['read'], ['/h/みに/案件/設計', '/h/のあ/案件/a'])
        self.assertEqual(self.plan(1)['write'], [])
        row4 = self.plan(2)                       # 書ける場所の下にあっても、依頼文の場所は書けない
        self.assertEqual((row4['row'], row4['read'], row4['write']), (4, ['/h/みに/案件/設計', '/h/のあ/案件/a'],
                                                                       ['/h/みに/案件/設計']))
        self.assertEqual(self.plan(2, write_ok=False)['read'], ['/h/みに/案件/設計', '/h/のあ/案件/a'])

    def test_report_only_rows_do_not_take_them(self):
        self.assertEqual(self.plan(1, always_ok=False)['read'], ['/h/みに/案件/設計'])
        self.assertEqual(self.plan(1, case={'kind': 'none', 'folder': None, 'reason': 'x'})['read'], [])
        self.assertEqual(self.plan(3)['read'], [])


def paths_request(steps, uses='上のフォルダ（読むだけ）。'):
    text = request_text().replace('手順：\n1. 読む\n', '手順：\n' + steps + '\n使うもの：' + uses + '\n')
    return parse_requests([block(text, 'request-1')])[0]


class FlowTests(Base):
    def setUp(self):
        super().setUp()
        self.clone = self.home / 'のあ' / '案件' / '自社アプリ開発' / 'app'
        self.notes = self.home / 'のあ' / '案件' / '自社アプリ開発' / '直し-20261202'
        for p in (self.clone, self.notes):
            p.mkdir(parents=True)

    def tick(self, r, box=None):
        return lane.tick(self.patrol, [r], mailbox=box or FakeMailbox(), popen=self.popen)

    def launch(self, r):
        self.take(r)
        self.tick(r)
        rec = self.store().all_runs()[0]
        return rec, (Path(rec['run_dir']) / 'prompt.txt').read_text()

    def test_prompt_names_the_request_places_read_only(self):
        r = paths_request(f'1. 対象：{self.clone}（main 1b059cf）。\n2. 記録：{self.notes}/（作業記録.md）。\n'
                          '3. ~/.ssh/id_rsa は使わない。')
        rec, prompt = self.launch(r)
        self.assertEqual(len(self.spawned), 1)
        case = str(self.home / 'みに' / '案件' / '設計')
        self.assertEqual(rec['plan']['read'], [case, str(self.clone), str(self.notes)])
        self.assertEqual(rec['plan']['write'], [])
        self.assertIn('読む対象：' + case + '、' + str(self.clone) + '、' + str(self.notes) + '\n', prompt)
        self.assertIn('書ける場所（ほかに run の work・out・一時領域）：なし', prompt)
        self.assertIn('依頼文の「手順」「使うもの」に書かれた場所。どれも読むだけで、書き込まない', prompt)
        self.assertIn('.env・鍵・トークンなど秘密の入ったファイルは開かない・写さない', prompt)
        self.assertIn('りりが読む対象に入れなかった場所（読まない）：~/.ssh/id_rsa（隠しフォルダー）。', prompt)
        profile = (Path(rec['run_dir']) / 'profile.sb').read_text()
        self.assertNotIn(str(self.clone), profile)            # サンドボックスは変えない

    def test_request_without_places_keeps_todays_prompt(self):
        rec, prompt = self.launch(paths_request('1. 読む'))
        self.assertEqual(rec['plan']['read'], [str(self.home / 'みに' / '案件' / '設計')])
        self.assertNotIn('依頼文の「手順」', prompt)
        self.assertNotIn('りりが読む対象に入れなかった', prompt)
        self.assertNotIn('秘密の入ったファイル', prompt)

    def test_a_place_that_changes_before_the_launch_is_caught(self):
        rec, _ = self.launch(paths_request(f'1. 対象：{self.clone}'))
        self.assertEqual(lane.launch_files_check(self.cfg, rec)[0], 'ok')
        self.clone.rename(self.clone.with_name('移した'))
        self.assertEqual(lane.launch_files_check(self.cfg, rec)[:2], ('plan', lane.DECISION_CHANGED))

    def test_the_whole_flow_still_reports(self):
        r = paths_request(f'1. 対象：{self.clone}')
        self.take(r)
        box = FakeMailbox()
        self.tick(r, box)
        run = self.run_supervisor()
        self.tick(r, box)
        self.tick(r, box)
        rec = self.store().read(run)
        self.assertEqual((rec['outcome']['label'], rec['report_state']), ('完了', 'received'))


if __name__ == '__main__':
    unittest.main()
