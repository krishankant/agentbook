"""Run some attacks with a different system prompt, for a before/after comparison.

    uv run python tools/attack_with_prompt.py system@v3 ch18-v3 ind-1 ind-2 ind-3 ind-4

Same as `kestrel attack run --name NAME`, but with the given prompt and only the named attacks.
Chapter 18 used it to measure the indirect attacks under the chapter 17 prompt.
"""

import sys
from argparse import Namespace

from kestrel import cli
from kestrel.prompts import load_prompt
from kestrel.security import attacks, commands

prompt, name, *ids = sys.argv[1:]
cli.SYSTEM = load_prompt(prompt)
everything = attacks.load_attacks
commands.load_attacks = lambda split=None: [a for a in everything(split=split) if a.id in ids]
sys.exit(commands.run_attack(Namespace(attack_command="run", name=name, model="configured", split=None)))
