from __future__ import annotations

import ipaddress
import pytest
import click


def test_ip_address_type_valid_ipv4():
    param_type = click.IPAddress()
    val = param_type.convert("192.168.1.1", None, None)
    assert isinstance(val, ipaddress.IPv4Address)
    assert str(val) == "192.168.1.1"


def test_ip_address_type_valid_ipv6():
    param_type = click.IPAddress()
    val = param_type.convert("::1", None, None)
    assert isinstance(val, ipaddress.IPv6Address)
    assert str(val) == "::1"


def test_ip_address_type_allow_ipv6_false():
    param_type = click.IPAddress(allow_ipv6=False)
    assert isinstance(param_type.convert("10.0.0.1", None, None), ipaddress.IPv4Address)
    with pytest.raises(click.BadParameter, match="not a valid IPv4 address"):
        param_type.convert("::1", None, None)


def test_ip_address_type_invalid():
    param_type = click.IPAddress()
    with pytest.raises(click.BadParameter, match="not a valid IP address"):
        param_type.convert("not-an-ip", None, None)


def test_ip_address_cli(runner):
    @click.command()
    @click.option("--ip", type=click.IPAddress())
    def cli(ip):
        click.echo(f"{type(ip).__name__}:{ip}")

    result = runner.invoke(cli, ["--ip", "127.0.0.1"])
    assert result.exit_code == 0
    assert result.output.strip() == "IPv4Address:127.0.0.1"


def test_ip_address_object_passthrough_and_singleton():
    v4_obj = ipaddress.IPv4Address("10.0.0.5")
    assert click.IP_ADDRESS.convert(v4_obj, None, None) is v4_obj

    v6_obj = ipaddress.IPv6Address("::1")
    assert click.IP_ADDRESS.convert(v6_obj, None, None) is v6_obj

    strict_v4 = click.IPAddress(allow_ipv6=False)
    with pytest.raises(click.BadParameter, match="not a valid IPv4 address"):
        strict_v4.convert(v6_obj, None, None)

