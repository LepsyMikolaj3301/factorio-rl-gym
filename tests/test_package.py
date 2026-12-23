import re

import factorio_rl_gym


def test_version_is_exposed():
    assert re.fullmatch(r"\d+\.\d+\.\d+", factorio_rl_gym.__version__)
