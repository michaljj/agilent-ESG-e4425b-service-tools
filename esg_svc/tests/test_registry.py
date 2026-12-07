"""The registry must agree with the shipped configuration files.

These tests read the original ``Test.ini`` / ``Adjust.ini`` / ``Dut.txt`` /
``devices.ini`` and compare them against :mod:`esg_svc.registry`.  If the
registry ever drifts from the shipped software, these fail.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from esg_svc import registry

HP_SVC = Path(__file__).resolve().parents[2] / "HP_SVC"
ESG_APDP = HP_SVC / "ESG_APDP"
DP = ESG_APDP / "DP"


def _read(name: str) -> str:
    return (ESG_APDP / name).read_text(encoding="latin-1").replace("\r\n", "\n")


def _section(text: str, model: str) -> str:
    match = re.search(
        r"^\[" + re.escape(model) + r"\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S
    )
    assert match, f"no [{model}] section"
    return match.group(1)


def _parse_ini(name: str, model: str) -> tuple[list[str], dict[str, str], dict[str, str]]:
    body = _section(_read(name), model)
    order: list[str] = []
    datapacks: dict[str, str] = {}
    descriptions: dict[str, str] = {}
    for line in body.split("\n"):
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key == "Tests":
            continue
        proc, _, field = key.partition(" ")
        if proc not in order:
            order.append(proc)
        if field == "datapack":
            datapacks[proc] = value.strip()
        elif field == "description":
            descriptions[proc] = value.strip()
    return order, datapacks, descriptions


@pytest.mark.parametrize(
    "specs,ini",
    [(registry.TESTS, "Test.ini"), (registry.ADJUSTMENTS, "Adjust.ini")],
    ids=["tests", "adjustments"],
)
def test_order_matches_ini(specs, ini):
    order, _, _ = _parse_ini(ini, registry.MODEL)
    assert [s.name for s in specs] == order


@pytest.mark.parametrize(
    "specs,ini",
    [(registry.TESTS, "Test.ini"), (registry.ADJUSTMENTS, "Adjust.ini")],
    ids=["tests", "adjustments"],
)
def test_datapacks_match_ini(specs, ini):
    _, datapacks, _ = _parse_ini(ini, registry.MODEL)
    for spec in specs:
        assert spec.datapack.lower() == datapacks[spec.name].lower(), spec.name


@pytest.mark.parametrize(
    "specs,ini",
    [(registry.TESTS, "Test.ini"), (registry.ADJUSTMENTS, "Adjust.ini")],
    ids=["tests", "adjustments"],
)
def test_descriptions_match_ini(specs, ini):
    _, _, descriptions = _parse_ini(ini, registry.MODEL)
    for spec in specs:
        assert spec.description == descriptions[spec.name], spec.name


def test_counts():
    assert len(registry.TESTS) == 18
    assert len(registry.ADJUSTMENTS) == 28
    assert len(registry.ALL) == 46


def test_orders_are_dense_and_unique():
    for specs in (registry.TESTS, registry.ADJUSTMENTS):
        assert [s.order for s in specs] == list(range(1, len(specs) + 1))


def test_every_datapack_exists():
    missing = [s.datapack for s in registry.ALL if not (DP / s.datapack).exists()]
    assert missing == []


def test_every_datapack_parses():
    from esg_svc.datapacks.parser import load

    for spec in registry.ALL:
        pack = load(DP / spec.datapack)
        assert pack.blocks, spec.datapack
        assert pack.block.datapoints, spec.datapack


def test_names_are_unique():
    names = [s.name for s in registry.ALL]
    assert len(names) == len(set(names))


def test_find_is_case_insensitive():
    assert registry.find("phar") is registry.find("PHAR")
    assert registry.find("Phar").kind is registry.Kind.TEST


def test_find_rejects_unknown():
    with pytest.raises(KeyError):
        registry.find("NOPE")


def test_dut_txt_lists_e4425b():
    text = _read("Dut.txt")
    assert "E4425B" in text


def test_devices_ini_address_and_driver():
    # devices.ini lives at the HP_SVC root, not under ESG_APDP.
    text = (HP_SVC / "devices.ini").read_text(encoding="latin-1").replace("\r\n", "\n")
    body = _section(text, registry.MODEL)
    address = re.search(r"^Default HP-IB Add\s*=\s*(\d+)", body, re.M)
    driver = re.search(r"^Driver\s*=\s*(\S+)", body, re.M)
    assert address, "Default HP-IB Add missing for E4425B"
    assert driver, "Driver missing for E4425B"
    assert int(address.group(1)) == registry.DEFAULT_HPIB_ADDRESS
    assert driver.group(1).lower() == registry.DRIVER_DLL.lower()
