"""Build shim: ship the skill tree inside the wheel.

All project metadata lives in pyproject.toml. This file only declares the
``skills`` directory as a data-carrying package so a plain (non-editable)
``pip install .`` places the ``skills/`` tree next to
``shortform_preflight_cli.py`` in site-packages, where the console entry
points look for it. Without this, the wheel contained only the CLI shim
and every console command failed with exit code 2 outside the source
checkout.
"""

from setuptools import setup

setup(
    packages=["skills"],
    package_data={
        "skills": [
            "*/*.md",
            "*/*.json",
            "*/*/*.py",
            "*/*/*.json",
            "*/*/*.md",
        ]
    },
)
