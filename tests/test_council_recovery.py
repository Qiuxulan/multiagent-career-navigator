import unittest
from tests.test_council import sample, Votes
from jnit.council import decide, L, P
from jnit.cooperation import Collaboration


class CouncilRecoveryTests(unittest.TestCase):
    def test_partial_success_survives_retry(self):
        class Flaky(Votes):
            def ask_bounded(self,stage,*args):
                if stage=="council."+L and stage not in self.called:
                    self.called.append(stage)
                    raise RuntimeError("connection unavailable")
                return super().ask_bounded(stage,*args)
        m=Flaky()
        h=sample()
        task={}
        with self.assertRaises(RuntimeError) as error:
            decide(m,h,task)
        self.assertEqual(error.exception.failed_roles,[L])
        self.assertEqual(len(task["council_cache"]),3)
        result=decide(m,h,task)
        self.assertEqual(m.called.count("council."+L),2)
        self.assertEqual(m.called.count("council."+P),1)
        self.assertEqual(sum(bool(o.get("reused")) for o in result.artifact["council"]["opinions"]),3)

    def test_modified_evidence_invalidates_cached_opinion(self):
        m=Votes()
        h=sample()
        task={}
        decide(m,h,task)
        h["协作状态"]["artifacts"][0]["findings"][0]["statement"]="修订后的事实"
        decide(m,h,task)
        self.assertEqual(m.called.count("council."+P),2)

    def test_failure_reports_actual_actor(self):
        c=Collaboration("方向")
        task=c.opening(P)
        error=RuntimeError("connection unavailable")
        error.failed_roles=[L]
        error.executor="四方合议"
        record=c.record_failure(task,error)
        self.assertEqual(record["role"],L)
        self.assertEqual(record["executor"],"四方合议")
