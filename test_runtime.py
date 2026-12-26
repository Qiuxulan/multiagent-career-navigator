import unittest
from jnit.scheduler import run


class Fake:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []

    def ask(self, prompt, data):
        self.calls.append({'input': data})
        return next(self.replies)


def reply(role='', task='', reason=''):
    return dict(answer='本轮结果', next_role=role, task=task, reason=reason)


class RuntimeTests(unittest.TestCase):
    def test_single_does_not_execute_handoff(self):
        model = Fake([reply('学习规划', '评估阶段投入', '影响方向选择')])
        result = run(model, '目标', role='个人分析')
        self.assertEqual(result['status'], 'single_completed')
        self.assertEqual(len(model.calls), 1)

    def test_handoffs_and_return_to_previous_role(self):
        model = Fake([reply('学习规划', '评估投入', '检查可行性'),
                      reply('个人分析', '核实经历', '影响阶段安排'), reply()])
        result = run(model, '目标')
        self.assertEqual([t['role'] for t in result['turns']], ['个人分析', '学习规划', '个人分析'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(model.calls[-1]['input']['讨论记录']['已有发言'][0]['answer'], '本轮结果')

    def test_limit_does_not_claim_completion(self):
        result = run(Fake([reply('学习规划', '评估投入', '检查可行性')]), '目标', max_turns=1)
        self.assertEqual(result['status'], 'turn_limit')

    def test_invalid_handoff_reports_error(self):
        result = run(Fake([reply('未知角色', '任务', '原因')]), '目标')
        self.assertEqual(result['status'], 'error')
        self.assertFalse(result['turns'])

    def test_error_preserves_completed_turns(self):
        result = run(Fake([reply('学习规划', '检查路径', '需要规划'), {'answer': 3}]), '目标')
        self.assertEqual(result['status'], 'error')
        self.assertEqual(len(result['turns']), 1)


if __name__ == '__main__':
    unittest.main()
