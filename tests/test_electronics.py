from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from keyboard_design.schema import XIAO_PLUS_GPIO, Design, Matrix, load

ROOT = Path(__file__).parents[1]
MATRIX = yaml.safe_load((ROOT / "config/electronics.yaml").read_text(encoding="utf-8"))["matrix"]


def test_every_key_has_its_own_pin_pair():
    design = load(ROOT / "config")
    m = design.electronics.matrix
    assert (len(m.rows), len(m.columns)) == (5, 6)
    assert len(set(m.rows + m.columns)) == 11
    assert len(set(XIAO_PLUS_GPIO.values())) == len(XIAO_PLUS_GPIO)


@pytest.mark.parametrize(
    "rows",
    [
        ["D6", "D7", "D8", "D9", "D0"],  # 列と重複
        ["D6", "D7", "D8", "D9", "D16"],  # バッテリー電圧の測定用
        ["D6", "D7", "D8", "D9", "D14"],  # NFC端子
        ["D6", "D7", "D8", "D9", "D20"],  # 存在しない
    ],
)
def test_bad_pins_are_rejected(rows):
    with pytest.raises(ValidationError):
        Matrix.model_validate(MATRIX | {"rows": rows})


@pytest.mark.parametrize("rows", [["D6", "D7", "D8", "D9"], ["D6", "D7", "D8", "D9", "D10", "D11"]])
def test_pin_count_must_match_layout(rows):
    data = load(ROOT / "config").model_dump()
    data["electronics"]["matrix"]["rows"] = rows
    with pytest.raises(ValidationError, match="一致しません"):
        Design.model_validate(data)
