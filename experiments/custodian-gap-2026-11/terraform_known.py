"""Known answer for terraform_fmt.py: its container run fails a badly formatted file and passes the same file
formatted. `python3 -I terraform_known.py <binary> <scratch>`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from terraform_fmt import fmt  # noqa: E402

binary, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
folder = work / "known"
(folder / "sub").mkdir(parents=True, exist_ok=True)
(folder / "sub/main.tf").write_text('resource "aws_sqs_queue" "q" {\nname="x"\n}\n')
print("badly formatted:", fmt(binary, folder))
(folder / "sub/main.tf").write_text('resource "aws_sqs_queue" "q" {\n  name = "x"\n}\n')
print("formatted:", fmt(binary, folder))
(folder / "sub/main.tf").unlink()
(folder / "sub").rmdir()
folder.rmdir()
