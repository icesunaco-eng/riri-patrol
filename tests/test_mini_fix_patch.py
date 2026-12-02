"""検証で不合格が出たら、みにが直してから完了報告する（2026-12-02 たかむね決定）。

決めたこと（AskUserQuestion への答え）：
- 範囲：みにの検証すべて
- 直し方：run の中で直し、パッチで返す（run に新しい権限は渡さない。push・PR は依頼した子）
- 確かめ：依頼した子がパッチを読んで試験を流してから、枝に入れて draft PR を出す
"""
import hashlib
import unittest

from riri import mini_lane as lane
from tests import test_mini_full_report as full
from tests.test_mini_lane import Base


def prompt(kind='通常（読むだけ）', row=3):
    rec = {'request_id': '💚20990101-1', 'requester': 'のあ', 'stage': 1}
    plan = {'row': row, 'kind': kind, 'read': ['/m/案件/設計'], 'write': []}
    return lane.compose_prompt('mini-x', rec, plan, [('request', 'りりへの依頼', '/r/input/request.txt')])


class PromptTests(unittest.TestCase):
    def test_a_normal_run_is_told_to_fix_and_return_a_patch(self):
        text = prompt()
        self.assertIn('\n' + lane.FIX_HEADING + '\n', text)
        for rule in lane.FIX_RULES:
            self.assertIn('\n- ' + rule + '\n', text)
        self.assertIn('落ちる試験を先に足してから直し', text)
        self.assertIn('git format-patch の形のパッチにして run の out に置き', text)
        self.assertIn('push・PR の作成・本番への反映はしない', text)
        self.assertIn('みにが直した部分は、みにの独立検証ではない', text)
        self.assertIn('直さずに残した指摘があれば 一部完了', text)
        # 権限は増やさない：書ける場所はなし、禁止の一覧はそのまま
        self.assertIn('書ける場所（ほかに run の work・out・一時領域）：なし', text)
        self.assertIn('- force push・履歴の書き換え・main への直接 push・マージ', text)
        self.assertIn('- 本番への反映・配備', text)
        # 最後の JSON の決まりより前に置く（最後の行は JSON の決まりのまま）
        self.assertLess(text.index(lane.FIX_HEADING), text.index('最後の返事は、決まった形の JSON だけにする'))

    def test_a_report_only_run_is_not_told_to_fix(self):
        for row in (1, 2):
            with self.subTest(row=row):
                text = prompt('報告だけ', row)
                self.assertNotIn(lane.FIX_HEADING, text)
                self.assertNotIn('git format-patch', text)


class PatchTests(Base):
    """みにが out に置いたパッチは、ほかの成果物と同じように りりが確かめて、証拠にハッシュが出る。"""

    # 全文の試験の土台を借りる（クラスごと継ぐと、あちらの試験まで二重に流れるので、道具だけ）
    tick = full.ArtifactTests.tick
    finished = full.ArtifactTests.finished
    answer_as = full.ArtifactTests.answer_as
    write_answer = full.ArtifactTests.write_answer
    made = full.ArtifactTests.made

    def test_a_patch_in_out_is_confirmed_and_the_report_is_complete(self):
        r, run = self.finished()
        data = b'From 0000 Mon Sep 17 00:00:00 2001\nSubject: [PATCH] fix\n\n---\n a | 1 +\n'
        patch_path = self.made(run, 'out', '0001-fix-stamp-card.patch', data)
        result = self.answer_as(run, artifacts=[patch_path],
                                report='総合判定は不合格。指摘2件を直した。パッチ：0001-fix-stamp-card.patch（元 34944ba）。'
                                       'みにが直した部分は、みにの独立検証ではない。')
        self.assertEqual(result['label'], '完了')
        self.assertEqual(result['artifacts_checked'], [{'path': patch_path, 'sha256': hashlib.sha256(data).hexdigest()}])
        rec = self.store().update(run, lambda x: {**x, 'outcome': result})
        body = lane.report_body(rec, result, self.cfg.secrets)
        self.assertIn('成果物=' + patch_path + '（sha256:' + hashlib.sha256(data).hexdigest()[:12] + '）', body)
        self.assertIn('パッチ：0001-fix-stamp-card.patch', body)

    def test_findings_left_unfixed_give_partial(self):
        r, run = self.finished()
        result = self.answer_as(run, result='一部完了', report='設計を変える指摘1件は直し方の案だけ書いた。')
        self.assertTrue(result['label'].startswith('一部完了'))

    def test_the_real_prompt_of_a_run_has_the_rules(self):
        r, run = self.finished()
        from pathlib import Path
        text = (Path(self.store().read(run)['run_dir']) / 'prompt.txt').read_text()
        self.assertIn(lane.FIX_HEADING, text)
        profile = (Path(self.store().read(run)['run_dir']) / 'profile.sb').read_text()
        self.assertNotIn('patch', profile)                 # サンドボックスは変えない


if __name__ == '__main__':
    unittest.main()
