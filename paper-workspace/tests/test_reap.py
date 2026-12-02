"""웹 쪽: 번역 CLI는 paper_run과 다른 세션이라 paper_run 그룹 SIGKILL이 닿지 않는다. paper_run이 SIGTERM에
답하지 않아 기다림이 끝나면, 그 사이 생긴 자손까지 기록해(신원) 끝내는지 실제 프로세스로 시험한다."""
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import helpers
from app import proctree
from app.jobs import JobManager


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")


@unittest.skipIf(os.name == "nt", "새 세션으로 그룹을 벗어난 자식(POSIX). Windows의 자식은 Job을 벗어나지 못한다(KILL_ON_JOB_CLOSE)")
class LateChildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.pids = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for pid in self.pids:
            if alive(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_child_started_during_grace_in_new_session_is_reaped(self):
        ready, child = self.t / "ready", self.t / "child.pid"
        code = textwrap.dedent(f"""
            import signal, subprocess, sys, time
            signal.signal(signal.SIGTERM, signal.SIG_IGN)              # SIGTERM에 답하지 않는 paper_run 흉내
            open({str(ready)!r}, "w").write("1")
            time.sleep(0.8)                                            # 웹이 처음 자손을 기록한 뒤에
            c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
            open({str(child)!r}, "w").write(str(c.pid))                # 번역 CLI처럼 새 세션 자식
            time.sleep(60)
        """)
        proc = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
        self.pids.append(proc.pid)
        self.addCleanup(proc.wait)
        self.assertTrue(helpers.wait_for(ready.exists, timeout=10))
        leader = JobManager._leader_identity(proc)
        self.assertIsNotNone(leader)
        self.assertEqual(proctree.descendants(proc.pid), {})          # 처음 기록할 때는 자손 없음
        res = JobManager._terminate(proc, grace=2, leader=leader)
        self.assertTrue(child.exists())
        cpid = int(child.read_text())
        self.pids.append(cpid)
        self.assertIn(cpid, res["tracked"])
        self.assertTrue(helpers.wait_for(lambda: not alive(cpid), timeout=5))
        self.assertEqual(res["remaining"], [])
        self.assertTrue(res["observed"])


if __name__ == "__main__":
    unittest.main()
