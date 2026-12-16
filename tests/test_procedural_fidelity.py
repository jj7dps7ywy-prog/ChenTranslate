"""Novel contrastive tests for explicit procedure-order and direction checks."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from procedural_fidelity import check_procedural_fidelity


class ProceduralFidelityTests(unittest.TestCase):
    def test_explicit_reversals(self):
        pairs = (
            ("Before you print the receipt, close the window.", "先打印收据，再关闭窗口。", "action_order"),
            ("Copy the photos after deleting the duplicates.", "先复制照片，然后删除重复项。", "action_order"),
            ("After opening the panel, check the meter.", "检查仪表后，打开面板。", "action_order"),
            ("Save the draft before you export the report.", "在保存草稿之前导出报告。", "action_order"),
            ("After downloading the patch, install the update.", "请将更新安装完成之后再下载补丁。", "action_order"),
            ("Before exporting the report, save the draft.", "首先把报告导出，随后请把草稿保存。", "action_order"),
            ("Turn right at the gate.", "请左转。", "direction"),
            ("Move the marker to the left side of the tray.", "把标记移到托盘右侧。", "direction"),
            ("Head north.", "朝南走。", "direction"),
            ("Walk to the west side.", "往东边走。", "direction"),
            ("Click on the left side.", "点击右侧。", "direction"),
            ("Swipe down.", "上滑。", "direction"),
            ("Move the parcel to the left.", "把东西向右移动。", "direction"),
        )
        for source, target, code in pairs:
            with self.subTest(source=source, target=target):
                issues = check_procedural_fidelity(source, target)
                self.assertEqual([issue.code for issue in issues], [code])
                self.assertEqual(issues[0].source, source)
                self.assertTrue(issues[0].instruction)

    def test_clear_correct_orders(self):
        pairs = (
            ("Before you print the receipt, close the window.", "先关闭窗口，再打印收据。"),
            ("Copy the photos after deleting the duplicates.", "删除重复项后，复制照片。"),
            ("After opening the panel, check the meter.", "检查仪表前，打开面板。"),
            ("Save the draft before you export the report.", "先导出报告？请先保存草稿，再导出。"),
            ("After downloading the patch, install the update.", "下载 补丁 后，再安装 更新。"),
            ("Turn right at the gate.", "请右转。"),
            ("Move the marker to the left side of the tray.", "把标记移到托盘左侧。"),
            ("Swipe down.", "往下滑。"),
        )
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertEqual(check_procedural_fidelity(source, target), ())

    def test_ambiguous_or_unsupported(self):
        pairs = (
            ("Before you print the receipt, close the window.", "打印收据并关闭窗口。"),
            ("Before you print the receipt, close the window.", "如果要先打印收据，再关闭窗口。"),
            ("Before you print the receipt, close the window.", "先打印，再关闭窗口。"),
            ("Before you export the report, save the draft.", "在导出按钮之后，保存草稿。"),
            ("Before you export the report, save the draft.", "先导出报告，或再保存草稿。"),
            ("If the lamp is green, save the draft before you export the report.", "先导出报告，再保存草稿。"),
            ("Do not save the draft before you export the report.", "先导出报告，再保存草稿。"),
            ("Save before exporting the report.", "先导出报告，再保存草稿。"),
            ("Save the draft before export settings.", "先导出设置，再保存草稿。"),
            ("Save the draft before you export the report...", "先导出报告，再保存草稿。"),
            ("Choose the right answer.", "请选择左边的答案。"),
            ("Walk right away.", "往左边走。"),
            ("Walk north-east.", "向西移动。"),
            ("Move left or right.", "向右移动。"),
            ("Turn left after you pass the window.", "请右转。"),
            ("Turn left.", "避免向右转。"),
            ("Turn left.", "无须向右转。"),
            ("Turn left.", "向右转或直走。"),
            ("Turn left.", "左右挪动。"),
            ("Turn left.", "向右上方挪动。"),
            ("Turn left.", "从右侧过去。"),
            ("Turn left.", "经过右侧的台阶后朝东北方向走。"),
            ("Turn left.", "如果挡路就向右转。"),
            ("Move to the east.", "向西南方移动。"),
            ("Swipe down.", "打开上面的菜单。"),
            ("Move the marker to the left.", "将托盘右侧的标志移动到左侧。"),
            ("Turn left.\nThere is a pad on the right.", "右转。"),
        )
        for source, target in pairs:
            with self.subTest(source=source, target=target):
                self.assertEqual(check_procedural_fidelity(source, target), ())


if __name__ == "__main__":
    unittest.main()
