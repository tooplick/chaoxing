# -*- coding: utf-8 -*-
"""章节检测判分修复的回归测试: 答案归一化、宽松正则解析与 parse_ok 标记."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.base import _parse_work_record_detail, normalize_answer_text  # noqa: E402


class NormalizeAnswerTextTest(unittest.TestCase):
    def test_judgement_variants(self):
        """对/错 与 true/false 两套表述应归一到同一值."""
        self.assertEqual(normalize_answer_text('true'), normalize_answer_text('对'))
        self.assertEqual(normalize_answer_text('false'), normalize_answer_text('错误'))
        self.assertNotEqual(normalize_answer_text('true'), normalize_answer_text('false'))

    def test_judge_letter_aliases(self):
        """单字母别名 T/F/1/0/Y/N/X 应与 true/false 归一一致(不被字母数字短路)."""
        self.assertEqual(normalize_answer_text('T'), 'TRUE')
        self.assertEqual(normalize_answer_text('F'), 'FALSE')
        self.assertEqual(normalize_answer_text('1'), 'TRUE')
        self.assertEqual(normalize_answer_text('0'), 'FALSE')
        self.assertEqual(normalize_answer_text('Y'), 'TRUE')
        self.assertEqual(normalize_answer_text('N'), 'FALSE')
        self.assertEqual(normalize_answer_text('X'), 'FALSE')

    def test_letter_answer_kept(self):
        """纯字母答案不能被前缀剥离破坏."""
        self.assertEqual(normalize_answer_text('B'), 'B')
        self.assertEqual(normalize_answer_text('a'), 'A')
        self.assertEqual(normalize_answer_text('10'), '10')

    def test_letter_prefix_stripped(self):
        """'B.按ESC键' 与 '按ESC键' 应视为同一答案."""
        self.assertEqual(normalize_answer_text('B. 按 ESC 键'), normalize_answer_text('按ESC键'))

    def test_same_format_multi_choice(self):
        """同格式的多选答案归一后必然相等(跨格式差异由分数兜底, 见方案 F2 局限)."""
        self.assertEqual(normalize_answer_text('A、B、C'), normalize_answer_text('A、B、C'))
        self.assertEqual(normalize_answer_text('A,B,C'), normalize_answer_text('ABC'))

    def test_empty_and_none(self):
        self.assertEqual(normalize_answer_text(None), '')
        self.assertEqual(normalize_answer_text(''), '')


def _detail_html(answer_block):
    return (
        '<div class="TiMu singleQuesId" data="100">'
        '<div class="Zy_TItle"><div>题干</div></div>'
        + answer_block +
        '</div>'
    )


class ParseWorkRecordDetailTest(unittest.TestCase):
    def test_exact_structure(self):
        """原有精确结构必须继续命中(向后兼容)."""
        html = _detail_html(
            '<span>我的答案：</span><div class="fl answerCon"> B </div>'
            '<span>正确答案：</span><div class="fl answerCon"> B </div>')
        qs = _parse_work_record_detail(html)
        self.assertEqual(len(qs), 1)
        self.assertTrue(qs[0]['parse_ok'])
        self.assertEqual(qs[0]['my_answer'], 'B')

    def test_extra_class_variant(self):
        """answerCon 带额外 class 的页面变体应命中宽松模式."""
        html = _detail_html(
            '<span>我的答案：</span><div class="fl answerCon colorDeep">A</div>'
            '<span>正确答案：</span><div class="fl answerCon colorGreen">B</div>')
        qs = _parse_work_record_detail(html)
        self.assertTrue(qs[0]['parse_ok'])
        self.assertEqual(qs[0]['my_answer'], 'A')
        self.assertEqual(qs[0]['correct_answer'], 'B')

    def test_span_variant(self):
        """答案写在 span 而非 div 的页面变体应命中."""
        html = _detail_html(
            '<span>我的答案：</span><span class="colorRed">true</span>'
            '<span>正确答案：</span><span class="colorGreen">对</span>')
        qs = _parse_work_record_detail(html)
        self.assertTrue(qs[0]['parse_ok'])
        self.assertEqual(qs[0]['my_answer'], 'true')

    def test_missing_answer_marks_unknown(self):
        """任一侧未命中 → parse_ok=False, 避免空串比较误判全错."""
        html = _detail_html('<span>我的答案：</span><div class="fl answerCon">A</div>')
        qs = _parse_work_record_detail(html)
        self.assertFalse(qs[0]['parse_ok'])
        self.assertEqual(qs[0]['my_answer'], 'A')
        self.assertEqual(qs[0]['correct_answer'], '')


class MarkedOnlyPageTest(unittest.TestCase):
    """真实页面变体: 不渲染"正确答案"文本, 用 marking_dui/marking_cuo 图标标记每题对错."""

    REAL_VARIANT = (
        '<div class="TiMu singleQuesId" data="215269937" id="question215269937">'
        '<div class="Zy_TItle clearfix"><i class="fl">4</i>'
        '<div class="clearfix fontLabel qtContent"><span class="newZy_TItle">【判断题】</span>题干甲</div></div>'
        '<div class="newAnswerBx"><div class="myAnswerBx marBot16"><div class="myAnswer">'
        '<span class="answerFont fl">我的答案：</span>'
        '<div class="fl answerCon">\n                对            </div>'
        '<p class="clear"></p></div>'
        '<div class="answerScore"><div class="CorrectOrNot fl">'
        '<span class="marking_dui"></span></div>'
        '<div class="fr newAnswerScore"><span class="scoreNum">16.7</span>分</div></div>'
        '</div></div>'
        '</div>'
        '<div class="TiMu singleQuesId" data="215269938" id="question215269938">'
        '<div class="Zy_TItle clearfix"><i class="fl">5</i>'
        '<div class="clearfix fontLabel qtContent"><span class="newZy_TItle">【判断题】</span>题干乙</div></div>'
        '<div class="newAnswerBx"><div class="myAnswerBx marBot16"><div class="myAnswer">'
        '<span class="answerFont fl">我的答案：</span>'
        '<div class="fl answerCon">\n                错            </div>'
        '<p class="clear"></p></div>'
        '<div class="answerScore"><div class="CorrectOrNot fl">'
        '<span class="marking_cuo"></span></div>'
        '<div class="fr newAnswerScore"><span class="scoreNum">0.0</span>分</div></div>'
        '</div></div>'
        '</div>'
        # 页面尾部的 JS 模板代码含同名选择器字符串, 不得干扰图标标记的判定
        '<script>var judgeEl = $(this).find(".answerScore .CorrectOrNot span");'
        'if(judgeEl.hasClass("marking_dui")){html += "dui";}'
        'else if(judgeEl.hasClass("marking_cuo")){html += "cuo";}</script>'
    )

    def test_marked_only_page_parses(self):
        qs = _parse_work_record_detail(self.REAL_VARIANT)
        self.assertEqual(len(qs), 2)
        self.assertTrue(qs[0]['parse_ok'])
        self.assertIs(qs[0]['marked_correct'], True)
        self.assertEqual(qs[0]['my_answer'], '对')
        self.assertTrue(qs[1]['parse_ok'])
        self.assertIs(qs[1]['marked_correct'], False)
        self.assertEqual(qs[1]['my_answer'], '错')

    def test_summarize_uses_marks(self):
        from api.base import _summarize_work_detail
        qs = _parse_work_record_detail(self.REAL_VARIANT)
        all_correct, feedback, unknown = _summarize_work_detail(qs)
        self.assertFalse(all_correct)
        self.assertEqual(unknown, 0)
        self.assertEqual(len(feedback), 1)
        self.assertIn('题干乙', feedback[0])

    def test_summarize_all_marked_correct(self):
        from api.base import _summarize_work_detail
        html = self.REAL_VARIANT.replace('marking_cuo', 'marking_dui')
        qs = _parse_work_record_detail(html)
        all_correct, feedback, unknown = _summarize_work_detail(qs)
        self.assertTrue(all_correct)
        self.assertEqual(feedback, [])
        self.assertEqual(unknown, 0)


if __name__ == '__main__':
    unittest.main()
