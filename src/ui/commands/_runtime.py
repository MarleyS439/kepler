"""Acesso dinâmico à fachada de ui.commands, para que monkeypatches no pacote continuem valendo."""

import sys


def package():
    return sys.modules[__package__]


def __getattr__(name: str):
    return getattr(package(), name)
