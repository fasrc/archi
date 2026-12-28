"""``_kept_characters`` marks the characters that shlex keeps (issue #917).

``_masked_command`` uses it to see the form that shlex gives an escaped
spelling of a secret value in the raw command. It must agree with
``_unquoted``, which reads the command with the shlex lexer itself.
"""

import pytest

from src.cli.utils.command_runner import _kept_characters, _unquoted


@pytest.mark.parametrize(
    "command",
    [
        "echo 'a b'\"c d\"",
        'echo "x\\\\y\\"z\\\'w\\$v"',
        "echo a\\ b\\'c\\\"d\\\\e",
        "echo '' \"\" 'it'\"'\"'s'",
        "echo \"a 'b' c\" 'd \"e\" f'",
        "echo 'a\\\\b\\'",
    ],
)
def test_the_kept_characters_are_the_text_that_shlex_reads(command):
    kept = _kept_characters(command)

    assert "".join(c for c, keep in zip(command, kept) if keep) == _unquoted(command)
