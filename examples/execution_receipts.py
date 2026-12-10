"""用真实本地进程演示项目验收回执，不联网。"""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.verification import Check, ProjectVerification
from python_agent.tools.shell import ShellRunner


def main():
    with TemporaryDirectory(prefix="agent-verification-") as directory:
        root = Path(directory)
        (root / "check.py").write_text(
            "from pathlib import Path\n"
            "failures = int(not Path('ready').exists())\n"
            "Path('report.xml').write_text(f'<testsuite tests=\"2\" failures=\"{failures}\" "
            "errors=\"0\" skipped=\"0\"/>')\n",
            encoding="utf-8",
        )
        shell = ShellRunner(root)
        check = Check(sys.executable, ("check.py",), ("report.xml",))
        verification = ProjectVerification(Workspace(root), {"unit": check})
        try:
            for expected in ("failed", "passed"):
                if expected == "passed":
                    (root / "ready").touch()
                verification.select("unit")
                run = verification.start("unit", root)
                result = shell.run(check.command, arguments=list(check.arguments), verification_run=run)
                receipt = verification.status()["unit"]
                assert receipt["exit_code"] == 0 and receipt["status"] == expected, receipt
                print(result)
            assert not verification.pending()
        finally:
            shell.close()


if __name__ == "__main__":
    main()
