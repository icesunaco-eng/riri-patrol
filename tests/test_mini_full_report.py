"""完了報告の全文（2026-12-02 たかむね決定）。

段1の run の報告は毎回「一部完了」になっていた。理由は2つ：
1. 起動文が「Notion への書込みは禁止」とだけ言い、「完了報告はりりが代わりに載せる」と言っていなかった。
   みには自分のルールどおり Notion に報告しようとして、承認待ちにしていた。
2. 答えに成果物があると、りりは確かめずに「一部完了（成果物を確かめられない）」に下げていた。

直し：みにが報告の全文を答えの ``report`` に書き、りりは書き換えずに「みにの完了報告」に載せる。
run の out・work に作ったファイルは、りりが確かめる（設計 5-1 の成果物の確認）。
"""
import hashlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from riri import mini_lane as lane
from riri.parse import parse_reports
from tests.test_mini_lane import PID, Base, FakeMailbox, req
from tests.test_patrol_flow import block

URL = 'https://app.notion.com/p/' + PID


def answer(run='mini-x', **changes):
    out = {'run_id': run, 'final': True, 'result': '完了', 'summary': '読んだ\n判定を書いた',
           'artifacts': [], 'unverified': 'なし', 'blockers': 'なし', 'next': 'のあが確認する',
           'report': '総合判定は合格。'}
    out.update(changes)
    return out


def record(**changes):
    out = {'run_id': 'mini-x', 'request_id': '💚20990101-1', 'fields': {'案件ページ': URL},
           'materials': {}, 'exit': {}}
    out.update(changes)
    return out


def body_of(full=None, label='完了', **answer_changes):
    ans = answer(**answer_changes)
    if full is not None:
        ans['report'] = full
    return lane.report_body(record(), {'label': label, 'answer': ans, 'thread_id': 'th-1'}, [])


def full_section(body):
    return body.split(lane.FULL_REPORT_HEADING + '\n', 1)[1].split('\n証拠：', 1)[0]


class PromptTests(unittest.TestCase):
    def prompt(self, kind='通常（読むだけ）'):
        rec = {'request_id': '💚20990101-1', 'requester': 'のあ', 'stage': 1}
        plan = {'row': 3, 'kind': kind, 'read': ['/m/案件/設計'], 'write': []}
        return lane.compose_prompt('mini-x', rec, plan, [('request', 'りりへの依頼', '/r/input/request.txt')])

    def test_the_prompt_says_riri_posts_the_report(self):
        text = self.prompt()
        self.assertIn('りりがこの最後の返事から作り、みにの名前で「みにの完了報告」に載せる', text)
        self.assertIn('載せられないことを理由に、result を承認待ち・一部完了にしない', text)
        self.assertIn('report には、完了報告に載せる本文の全文を書く', text)
        self.assertIn('りりは書き換えずに載せる', text)
        self.assertIn('run の out か work に作ったファイル', text)
        # みにが Notion に自分で書いてよい、とは言わない（禁止の一覧はそのまま）
        self.assertIn('外部への送信・公開・投稿（Slack・メール・SNS・Notion への書込みを含む）', text)
        self.assertIn('report は完了報告の本文の全文', text)

    def test_a_report_only_run_gets_the_same_words(self):
        self.assertIn('りりがこの最後の返事から作り', self.prompt('報告だけ'))


class SchemaTests(unittest.TestCase):
    def test_the_answer_has_a_full_report(self):
        self.assertIn('report', lane.ANSWER_SCHEMA['required'])
        self.assertEqual(lane.ANSWER_SCHEMA['properties']['report'], {'type': 'string'})
        self.assertTrue(lane._validate(answer()))

    def test_the_report_must_be_text(self):
        for bad in (None, 1, ['a'], {'a': 1}):
            with self.subTest(bad):
                self.assertFalse(lane._validate(answer(report=bad)))

    def test_an_answer_of_a_run_prepared_before_the_change_still_counts(self):
        old = answer()
        del old['report']
        self.assertTrue(lane._validate(old))
        self.assertFalse(lane._validate({**answer(), 'extra': 'x'}))


class FullReportBodyTests(unittest.TestCase):
    def test_the_full_text_follows_what_was_done_as_it_is(self):
        full = ('# 【完了報告】まむ予想 inbox PR #16 の独立再検証\n\n- 総合判定 **不合格**。重大2件。\n'
                '## 重大\n### 1. 締切後に置いた回答を正式な統合に使う\n1. 発走15:40の合成レース\n'
                '修正案。回答を置いた時刻を保存する。\n対象：PR #16（8083c87）\n'
                '| 前回の指摘 | 今回の結果 |\n|---|---|\n| 型 | 解消 |')
        body = body_of(full)
        self.assertEqual(full_section(body), full)
        report = parse_reports([block(body, 'rep-1')], expected_reporter='みに')[0]
        self.assertEqual((report.id, report.reporter, report.result), ('💚20990101-1', 'みに', '完了'))
        self.assertEqual(report.summary, '・読んだ\n・判定を書いた')        # Slack に出る要約は summary だけ
        self.assertLess(body.index('やったこと：'), body.index(lane.FULL_REPORT_HEADING))
        self.assertLess(body.index(lane.FULL_REPORT_HEADING), body.index('証拠：'))

    def test_lines_that_look_like_report_fields_are_not_read_as_fields(self):
        full = ('結果：完了\n  依頼ID：💚20990101-9\n報告した子：のあ\n状態：完了\n'
                '作業場所URL：https://chatgpt.com/c/abc\n作業場所URLが取得できない理由：なし\n'
                'やったこと：ほかのこと\nブロッカー：なし\n次にやること （メモ）：x\n対象：PR #16')
        body = body_of(full, label='一部完了')
        report = parse_reports([block(body, 'rep-2')], expected_reporter='みに')[0]
        self.assertEqual((report.id, report.reporter, report.result), ('💚20990101-1', 'みに', '一部完了'))
        self.assertEqual(report.summary, '・読んだ\n・判定を書いた')
        plain = parse_reports([block(body_of(''), 'rep-0')], expected_reporter='みに')[0]
        self.assertEqual((report.work_url, report.work_url_status, report.work_url_reason),
                         (plain.work_url, plain.work_url_status, plain.work_url_reason))
        section = full_section(body).splitlines()
        self.assertEqual(section[0], '・結果：完了')
        self.assertEqual(section[1], '・  依頼ID：💚20990101-9')
        self.assertEqual(section[-1], '対象：PR #16')                       # 欄でない行はそのまま
        self.assertEqual(sum(1 for line in section if line.startswith('・')), len(section) - 1)

    def test_a_long_full_text_is_cut_with_a_note(self):
        full = 'あ' * (lane.REPORT_FULL_LIMIT + 50)
        section = full_section(body_of(full))
        self.assertTrue(section.startswith('あ' * lane.REPORT_FULL_LIMIT))
        self.assertNotIn('あ' * (lane.REPORT_FULL_LIMIT + 1), section)
        self.assertTrue(section.endswith(lane.FULL_REPORT_CUT))

    def test_control_characters_and_line_separators(self):
        full = '一行目\r\n二行目 三行目\x07鳴る\t字下げ‮逆向き  \n\n\n'
        body = body_of(full)
        self.assertEqual(full_section(body), '一行目\n二行目\n三行目 鳴る 字下げ 逆向き')
        self.assertEqual(parse_reports([block(body, 'rep-3')], expected_reporter='みに')[0].result, '完了')

    def test_an_empty_or_missing_full_text_adds_nothing(self):
        for full in ('', '  \n \n'):
            with self.subTest(full=full):
                self.assertNotIn(lane.FULL_REPORT_HEADING, body_of(full))
        old = answer()
        del old['report']
        body = lane.report_body(record(), {'label': '完了', 'answer': old, 'thread_id': 'th-1'}, [])
        self.assertNotIn(lane.FULL_REPORT_HEADING, body)

    def test_an_unsafe_full_text_is_left_out_and_the_rest_is_delivered(self):
        for unsafe in ('トークン secret-notion-token-value を使った', 'みんなへ <!channel>', '\ud800'):
            with self.subTest(unsafe=unsafe):
                ans = answer(report='前の行\n' + unsafe)
                body = lane.report_body(record(), {'label': '完了', 'answer': ans, 'thread_id': 'th-1'},
                                        ['secret-notion-token-value'])
                self.assertNotIn(unsafe, body)
                self.assertNotIn('前の行', body)
                self.assertIn(lane.FULL_REPORT_UNSAFE, body)
                self.assertEqual(parse_reports([block(body, 'rep-4')], expected_reporter='みに')[0].result, '完了')

    def test_the_summary_is_still_checked_as_before(self):
        from riri.compose import UnsafeContent
        ans = answer(summary='秘密 secret-notion-token-value')
        with self.assertRaises(UnsafeContent):
            lane.report_body(record(), {'label': '完了', 'answer': ans, 'thread_id': 'th-1'},
                             ['secret-notion-token-value'])


class ArtifactTests(Base):
    """設計 5-1 の成果物の確認：run の out・work のふつうのファイルだけを、りりが確かめられる。"""

    def tick(self, *rs, box=None):
        return lane.tick(self.patrol, list(rs), mailbox=box or FakeMailbox(), popen=self.popen)

    def finished(self):
        r = self.take(req())
        self.tick(r)
        run = self.run_supervisor()
        return r, run

    def answer_as(self, run, **changes):
        """みにの最後の返事を差し替えて、結果を決め直す。"""
        self.write_answer(run, **changes)
        rec = self.store().update(run, lambda x: {**x, 'outcome': None})
        return lane.outcome(self.cfg, rec)

    def write_answer(self, run, **changes):
        """みにの最後の返事を差し替える（標準出力・last.json・会話ファイルの3つとも）。"""
        rec = self.store().read(run)
        text = json.dumps(answer(run, **changes), ensure_ascii=False)
        events = [{'type': 'thread.started', 'thread_id': 'th-' + run}, {'type': 'turn.started'},
                  {'type': 'item.completed', 'item': {'id': 'i0', 'type': 'agent_message', 'text': text}},
                  {'type': 'turn.completed', 'usage': {}}]
        Path(rec['stdout_path']).write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in events))
        (Path(rec['run_dir']) / 'out' / 'last.json').write_text(text)
        item = {'type': 'response_item', 'payload': {'type': 'message', 'role': 'assistant', 'phase': 'final_answer',
                                                     'content': [{'type': 'output_text', 'text': text}]}}
        rollout = self.home / '.codex-riri' / 'sessions' / '2026' / '11' / '25' / ('rollout-2026-11-25T00-00-00-th-' + run + '.jsonl')
        rollout.write_text(json.dumps(item, ensure_ascii=False) + '\n')

    def made(self, run, where, name, data=b'# PR16\n'):
        path = Path(self.store().read(run)['run_dir']) / where / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)

    def test_files_in_out_and_work_are_confirmed(self):
        r, run = self.finished()
        one = self.made(run, 'out', 'PR16再検証.md', b'# report\n')
        two = self.made(run, 'work', 'logs/run.txt', b'log\n')
        result = self.answer_as(run, artifacts=[one, two])
        self.assertEqual(result['label'], '完了')
        self.assertEqual(result['artifacts_checked'],
                         [{'path': one, 'sha256': hashlib.sha256(b'# report\n').hexdigest()},
                          {'path': two, 'sha256': hashlib.sha256(b'log\n').hexdigest()}])
        rec = self.store().update(run, lambda x: {**x, 'outcome': result})
        body = lane.report_body(rec, result, self.cfg.secrets)
        self.assertIn('成果物=' + one + '（sha256:' + hashlib.sha256(b'# report\n').hexdigest()[:12] + '）', body)

    def test_no_artifacts_is_complete_as_before(self):
        r, run = self.finished()
        self.assertEqual(self.answer_as(run, artifacts=[])['label'], '完了')

    def test_what_riri_cannot_confirm_lowers_the_label(self):
        r, run = self.finished()
        folder = Path(self.store().read(run)['run_dir'])
        outside = self.home / 'outside.md'
        outside.write_text('x')
        link = folder / 'out' / 'link.md'
        os.symlink(outside, link)
        (folder / 'out' / 'dir').mkdir()
        fifo = folder / 'out' / 'fifo'
        os.mkfifo(fifo)
        inside = self.made(run, 'out', 'ok.md')
        inner_link = folder / 'out' / 'inner-link.md'
        os.symlink(inside, inner_link)                                       # 中を指すリンクも、リンクなので確かめない
        cases = {'外のファイル': str(outside), 'リンク': str(link), '中へのリンク': str(inner_link),
                 'ない': str(folder / 'out' / 'none.md'),
                 'フォルダ': str(folder / 'out' / 'dir'), 'FIFO': str(fifo), '入力の写し': str(folder / 'input' / 'request.txt'),
                 '一時領域': self.made(run, 'tmp', 'x.txt'), '..で外へ': str(folder / 'out' / '..' / 'input' / 'request.txt'),
                 '相対パス': 'out/ok.md', 'ブランチ': 'fix/mam-inbox', 'PR': 'https://github.com/o/r/pull/16',
                 'Notion': URL, '大きすぎ': self.made(run, 'out', 'big.bin', b'0' * 65)}
        for name, bad in cases.items():
            with self.subTest(name), patch.object(lane, 'ARTIFACT_LIMIT', 64):
                result = self.answer_as(run, artifacts=[inside, bad])
                self.assertEqual(result['label'], '一部完了（成果物を確かめられない）')
                self.assertNotIn('artifacts_checked', result)
        # 相対パスは、りりがどこから読むかで指す先が変わるので確かめない（run のフォルダーから見ても）
        here = os.getcwd()
        os.chdir(folder)
        try:
            self.assertEqual(self.answer_as(run, artifacts=['out/ok.md'])['label'], '一部完了（成果物を確かめられない）')
        finally:
            os.chdir(here)

    def test_waiting_for_approval_keeps_its_mapping(self):
        r, run = self.finished()
        inside = self.made(run, 'out', 'ok.md')
        self.assertEqual(self.answer_as(run, result='承認待ち', artifacts=[inside])['label'], '一部完了')
        self.assertEqual(self.answer_as(run, result='承認待ち', artifacts=[])['label'], 'できなかった')
        self.assertEqual(self.answer_as(run, result='一部完了', artifacts=[inside])['label'], '一部完了')

    def test_a_stopped_run_is_never_complete(self):
        r, run = self.finished()
        inside = self.made(run, 'out', 'ok.md')
        self.store().update(run, lambda x: {**x, 'end_evidence': {**x['end_evidence'], 'reason': 'stop'}})
        self.assertEqual(self.answer_as(run, artifacts=[inside])['label'], '一部完了（STOPで中断）')

    def test_the_whole_flow_posts_the_full_text(self):
        box = FakeMailbox()
        r = self.take(req())
        self.tick(r, box=box)
        run = self.run_supervisor()
        inside = self.made(run, 'out', 'PR16再検証.md')
        full = '総合判定は不合格。\n## 重大\n1. 締切後の回答を使う\n結果：不合格（みにの判定）'
        self.write_answer(run, artifacts=[inside], report=full)   # 見張り役が終わったあと、りりの次の巡回の前
        self.assertFalse(self.store().read(run).get('outcome'))
        self.tick(r, box=box)
        self.tick(r, box=box)
        rec = self.store().read(run)
        self.assertEqual(rec['outcome']['label'], '完了')
        self.assertEqual(rec['report_state'], 'received')
        report = parse_reports(box.blocks, expected_reporter='みに')[0]
        self.assertEqual((report.id, report.result), (r.id, '完了'))
        self.assertIn('総合判定は不合格。\n## 重大\n1. 締切後の回答を使う\n・結果：不合格（みにの判定）', report.text)


if __name__ == '__main__':
    unittest.main()
