"""저장소 root 와 원자료 위치. 원자료는 data/raw(git 에 넣지 않는 link)에 두거나 P57_DATA_RAW 로 지정한다."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_RAW = Path(os.environ.get("P57_DATA_RAW", ROOT / "data" / "raw"))
ARCHIVE = DATA_RAW / "archive"
